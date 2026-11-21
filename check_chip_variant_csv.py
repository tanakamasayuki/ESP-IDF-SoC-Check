#!/usr/bin/env python3
"""チップ品種名 (型番) と、その判定に使う eFuse ビット位置の表を esptool の判定ロジックから作る。

  python3 check_chip_variant_csv.py variants   型番 <-> 値の条件
  python3 check_chip_variant_csv.py fields     値 <-> eFuse のブロック/ビット位置

esptool-master/esptool/targets/<chip>.py のクラス定義を ast で読み、eFuse を読む関数
(get_pkg_version() など) と get_chip_description() だけを取り出して、偽の eFuse メモリの上で実行する。
esptool 本体は import しないので依存パッケージは不要。

出力する 2 つの表だけで「eFuse のビット -> 値 -> 型番」が esptool と同じ結果になることを、
全ビットパターンで検証してから出力する (合わなければ異常終了)。
"""
import ast
import itertools
import os
import sys

ESPTOOL_TARGETS = "esptool-master/esptool/targets"
IDF_SOC = "esp-idf-master/components/soc"
IDF_EFUSE = "esp-idf-master/components/efuse"

# 値の名前 -> esptool の読み出し関数
GETTERS = {
    "pkg_version": "get_pkg_version",
    "flash_cap": "get_flash_cap",
    "psram_cap": "get_psram_cap",
    "temp": "get_temp",
    "flash_vendor": "get_flash_vendor",
    "major_rev": "get_major_chip_version",
    "minor_rev": "get_minor_chip_version",
}
GETTER_KEYS = {v: k for k, v in GETTERS.items()}
# get_chip_description() が関数を通さず直接読む eFuse: (チップ, read_efuse のワード, マスク) -> 値の名前
DIRECT_READS = {("esp32", 3, 1): "single_core"}
# 読み出し関数が使ったベースアドレス定数 -> eFuse ブロック名
BLOCK_CONSTS = {"EFUSE_RD_REG_BASE": "EFUSE_BLK0", "EFUSE_BLOCK1_ADDR": "EFUSE_BLK1", "EFUSE_BLOCK2_ADDR": "EFUSE_BLK2"}
# (チップ, アドレス) -> (ブロック名, ブロック先頭のアドレス)。probe 中に記録する
ADDR_BLOCK = {}


def fail(message):
    print("check_chip_variant_csv.py: " + message, file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------- esptool のクラスを読む

def load_classes():
    classes = {}
    main = {}
    for filename in sorted(os.listdir(ESPTOOL_TARGETS)):
        if not filename.endswith(".py"):
            continue
        path = os.path.join(ESPTOOL_TARGETS, filename)
        tree = ast.parse(open(path, encoding="utf-8").read())
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            classes[node.name] = {
                "bases": [b.id for b in node.bases if isinstance(b, ast.Name)],
                "body": node.body,
                "path": path,
            }
            if node.name.endswith("ROM") and filename[:-3] not in main:
                main[filename[:-3]] = node.name
    return classes, main


def build_chip(classes, class_name):
    """継承をたどって、クラス定数と関数を 1 つにまとめる。"""
    chain = []
    while class_name in classes:
        chain.append(classes[class_name])
        class_name = classes[class_name]["bases"][0] if classes[class_name]["bases"] else None
    consts, methods = {}, {}
    for cls in reversed(chain):
        for node in cls["body"]:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                try:
                    consts[node.targets[0].id] = eval(compile(ast.Expression(node.value), cls["path"], "eval"), {}, dict(consts))
                except Exception:
                    pass  # eFuse の読み出しに関係しない定数
            elif isinstance(node, ast.FunctionDef):
                scope = {}
                exec(compile(ast.Module(body=[node], type_ignores=[]), cls["path"], "exec"), scope)
                methods[node.name] = scope[node.name]
    return consts, methods


class FakeChip:
    """esptool の関数を偽の eFuse メモリの上で動かす。"""

    def __init__(self, chip, consts, methods, memory=None, background=0, overrides=None):
        self._chip = chip
        self._consts = consts
        self._methods = methods
        self._memory = memory or {}
        self._background = background
        self._overrides = overrides  # 値の名前 -> 値 (関数の結果を直接指定する)
        self.reads = []
        self._base = None

    def __getattr__(self, name):
        if self._overrides is not None and name in GETTER_KEYS:
            return lambda: self._override(GETTER_KEYS[name])
        if name in self._methods:
            return lambda *args: self._methods[name](self, *args)
        if name in self._consts:
            if name in BLOCK_CONSTS:
                self._base = (BLOCK_CONSTS[name], self._consts[name])  # 直後の read_reg がどのブロックか
            return self._consts[name]
        raise AttributeError(f"{self._chip}: unsupported access self.{name}")

    def _override(self, key):
        if key not in self._overrides:
            raise KeyError(key)
        return self._overrides[key]

    def read_reg(self, addr, *args):
        if self._overrides is not None:
            raise AttributeError(f"{self._chip}: get_chip_description() reads register 0x{addr:x} directly")
        self.reads.append(addr)
        if self._base is not None and 0 <= addr - self._base[1] < 4 * 8:
            ADDR_BLOCK[(self._chip, addr)] = self._base
        self._base = None
        return self._memory.get(addr, self._background)

    def read_efuse(self, word):
        if self._overrides is not None:
            for (chip, w, mask), key in DIRECT_READS.items():
                if chip == self._chip and w == word:
                    return self._override(key) * mask
            raise AttributeError(f"{self._chip}: get_chip_description() reads eFuse word {word} directly")
        if "read_efuse" in self._methods:
            return self._methods["read_efuse"](self, word)
        return self.read_reg(self._consts["EFUSE_RD_REG_BASE"] + 4 * word)


# ---------------------------------------------------------------- eFuse のビット位置を割り出す

def locate(chip, addr, bit):
    """レジスタのアドレスとビット -> (ブロック名, ブロック内のビット位置)"""
    if (chip, addr) in ADDR_BLOCK:
        block, base = ADDR_BLOCK[(chip, addr)]
        return block, (addr - base) * 8 + bit
    return f"register 0x{addr:08X}", bit


def probe(chip, consts, methods, getter):
    """読み出し関数が見ているビットを 1 つずつ反転させて調べる。

    戻り値: bits = [(addr, bit), ...] (下位から) と、全ビットパターンでの結果 table = {生の値: 関数の結果}
    """
    def call(memory, background):
        fake = FakeChip(chip, consts, methods, memory, background)
        return methods[getter](fake), fake.reads

    ones = 0xFFFFFFFF
    base0, reads0 = call({}, 0)
    base1, reads1 = call({}, ones)
    bits = []
    for addr in sorted(set(reads0 + reads1)):
        for bit in range(32):
            changed0 = call({addr: 1 << bit}, 0)[0] != base0
            changed1 = call({addr: ones ^ (1 << bit)}, ones)[0] != base1
            if changed0 or changed1:
                weight = call({addr: 1 << bit}, 0)[0]
                bits.append((weight if isinstance(weight, int) and weight else 1 << 62, addr, bit))
    # 結果への重みが小さいビットを下位にする (重みが分からないものはアドレス順)
    bits = [(addr, bit) for _, addr, bit in sorted(bits)]
    if len(bits) > 12:
        fail(f"{chip}: {getter}() depends on {len(bits)} bits")

    table = {}
    for raw in range(1 << len(bits)):
        memory = {}
        for i, (addr, bit) in enumerate(bits):
            if raw >> i & 1:
                memory[addr] = memory.get(addr, 0) | 1 << bit
        table[raw] = call(memory, 0)[0]
    return bits, table


def probe_chip(chip, consts, methods):
    """値の名前 -> {bits, table, linear}"""
    fields = {}
    for key, getter in GETTERS.items():
        if getter not in methods:
            continue
        try:
            bits, table = probe(chip, consts, methods, getter)
        except AttributeError:
            continue  # このチップでは使えない読み出し関数 (get_chip_description() が使っていなければ問題ない)
        if not bits:
            continue
        fields[key] = {"bits": bits, "table": table, "linear": all(raw == value for raw, value in table.items())}
    for (c, word, mask), key in DIRECT_READS.items():
        if c == chip:
            addr = consts["EFUSE_RD_REG_BASE"] + 4 * word
            ADDR_BLOCK[(chip, addr)] = ("EFUSE_BLK0", consts["EFUSE_RD_REG_BASE"])
            bits = [(addr, b) for b in range(32) if mask >> b & 1]
            fields[key] = {"bits": bits, "table": {raw: raw for raw in range(1 << len(bits))}, "linear": True}
    return fields


# ---------------------------------------------------------------- 型番と条件を列挙する

def dimension_values(fields, dim):
    """get_chip_description() に渡す値の候補。revision は (major, minor)。"""
    if dim == "revision":
        return sorted(itertools.product(dimension_values(fields, "major_rev"), dimension_values(fields, "minor_rev")))
    if dim == "flash_vendor":
        return sorted(fields[dim]["table"])  # 条件は eFuse の生の値で書く
    return sorted(set(fields[dim]["table"].values()))


def describe_name(chip, consts, methods, fields, values):
    overrides = dict(values)
    if "revision" in overrides:
        overrides["major_rev"], overrides["minor_rev"] = overrides.pop("revision")
    if "flash_vendor" in overrides:
        overrides["flash_vendor"] = fields["flash_vendor"]["table"][overrides["flash_vendor"]]
    fake = FakeChip(chip, consts, methods, overrides=overrides)
    return methods["get_chip_description"](fake).split(" (revision")[0]


def enumerate_names(chip, consts, methods, fields):
    """使われた値の種類を調べながら全組み合わせを実行し、{型番: [値の組み合わせ, ...]} を返す。"""
    dims = []
    while True:
        names = {}
        try:
            for combo in itertools.product(*(dimension_values(fields, d) for d in dims)):
                values = dict(zip(dims, combo))
                names.setdefault(describe_name(chip, consts, methods, fields, values), []).append(values)
        except KeyError as e:
            dim = "revision" if e.args[0] in ("major_rev", "minor_rev") else e.args[0]
            if dim in dims or (dim != "revision" and dim not in fields) or (dim == "revision" and "major_rev" not in fields):
                fail(f"{chip}: cannot find where '{dim}' is read from")
            dims.append(dim)
            continue
        return dims, names


def split_rectangles(dims, combos):
    """条件を「項目ごとの値の集合」の組 (直積) に分ける。1 つで表せなければ値の種類が多い項目で分割する。"""
    sets = {d: {c[d] for c in combos} for d in dims}
    size = 1
    for d in dims:
        size *= len(sets[d])
    if size == len(combos):
        return [sets]
    split = max(dims, key=lambda d: len(sets[d]))
    groups = {}
    for c in combos:
        rest = tuple(sorted((d, c[d]) for d in dims if d != split))
        groups.setdefault(rest, set()).add(c[split])
    merged = {}
    for rest, values in groups.items():
        merged.setdefault(frozenset(values), []).append(rest)
    result = []
    for values, rests in merged.items():
        sub = [dict(rest, **{split: v}) for rest in rests for v in values]
        result.extend(split_rectangles(dims, sub))
    return result


def format_revision(seen, full):
    first, last = full.index(seen[0]), full.index(seen[-1])
    if last - first + 1 != len(seen):
        return "revision=" + ",".join(f"v{a}.{b}" for a, b in seen)
    if first == 0:
        return "revision<v%d.%d" % full[last + 1]
    if last == len(full) - 1:
        return "revision>=v%d.%d" % seen[0]
    return "revision=v%d.%d..v%d.%d" % (seen[0] + seen[-1])


def format_condition(fields, dims, rect):
    """全範囲で成り立つ項目は省く。"""
    parts = []
    for d in dims:
        full = dimension_values(fields, d)
        seen = [v for v in full if v in rect[d]]
        if len(seen) == len(full):
            continue
        if d == "revision":
            parts.append(format_revision(seen, full))
            continue
        excluded = [v for v in full if v not in rect[d]]
        op, shown = ("!=", excluded) if len(excluded) <= 2 and len(seen) > 2 else ("=", seen)
        text = d + op + ",".join(str(v) for v in shown)
        if d == "flash_vendor":
            text += " (" + ",".join(fields[d]["table"][v] or "none" for v in shown) + ")"
        parts.append(text)
    return "; ".join(parts)


def is_unknown(name):
    return "?" in name or "unknown" in name.lower()


def build_variants(chip, consts, methods, fields):
    """[(型番, 条件の直積)] と、条件に使われた値の種類"""
    dims, names = enumerate_names(chip, consts, methods, fields)
    rows = []
    for name, combos in names.items():
        if is_unknown(name):
            continue
        for rect in split_rectangles(dims, combos):
            rows.append((name, rect))
    return dims, rows


# ---------------------------------------------------------------- 検証: eFuse のビット -> 表 -> 型番

def verify(chip, consts, methods, fields, dims, rows):
    """出力する表だけで引いた型番が、esptool を偽の eFuse メモリの上で動かした結果と一致するか全数確認する。"""
    keys = []
    for d in dims:
        keys.extend(["major_rev", "minor_rev"] if d == "revision" else [d])
    for raws in itertools.product(*(range(1 << len(fields[k]["bits"])) for k in keys)):
        memory = {}
        values = {}
        for k, raw in zip(keys, raws):
            for i, (addr, bit) in enumerate(fields[k]["bits"]):
                if raw >> i & 1:
                    memory[addr] = memory.get(addr, 0) | 1 << bit
            # 表から引くときの値: ビットを並べた値そのもの。そうでない項目は fields 表に「non-linear」と書いてある
            values[k] = raw if (fields[k]["linear"] or k == "flash_vendor") else fields[k]["table"][raw]
        if "major_rev" in values:
            values["revision"] = (values.pop("major_rev"), values.pop("minor_rev"))

        expected = methods["get_chip_description"](FakeChip(chip, consts, methods, memory)).split(" (revision")[0]
        found = [name for name, rect in rows if all(values[d] in rect[d] for d in dims)]
        if len(found) > 1 or (found and found[0] != expected) or (not found and not is_unknown(expected)):
            fail(f"{chip}: table lookup {found} != esptool '{expected}' for {values}")


# ---------------------------------------------------------------- eFuse 項目表

def load_idf_fields(chip):
    """ESP-IDF の eFuse テーブル: [(項目名, ブロック, 開始ビット, ビット数)]"""
    path = os.path.join(IDF_EFUSE, chip, "esp_efuse_table.csv")
    rows = []
    if not os.path.exists(path):
        return rows
    name = ""
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split(",", 4)]
        if len(cols) < 4 or not cols[2].isdigit() or not cols[3].isdigit():
            continue
        name = cols[0] or name  # 名前が空の行は直前の項目の続き
        if "." not in name:
            rows.append((name, cols[1], int(cols[2]), int(cols[3])))
    return rows


def field_rows(chip, fields, dims, idf_fields):
    """値の名前ごとに、連続するビットをまとめた行を返す。型番の条件に使われ、検証を通った項目だけを出す。"""
    used = []
    for d in dims:
        used.extend(["major_rev", "minor_rev"] if d == "revision" else [d])
    rows = []
    for key, field in fields.items():
        if key not in used:
            continue
        located = [locate(chip, addr, bit) for addr, bit in field["bits"]]
        start = 0
        while start < len(located):
            end = start
            while end + 1 < len(located) and located[end + 1] == (located[end][0], located[end][1] + 1):
                end += 1
            block, bit_start = located[start]
            count = end - start + 1
            names = [n for n, b, s, c in idf_fields if b == block and s < bit_start + count and bit_start < s + c]
            note = ""
            if key == "flash_vendor":
                note = "; ".join(f"{raw}={name}" for raw, name in sorted(field["table"].items()) if name)
            elif not field["linear"]:
                note = "non-linear: " + "; ".join(f"{raw}->{value}" for raw, value in sorted(field["table"].items()))
            rows.append((chip, key, block, bit_start, count, start, ",".join(dict.fromkeys(names)), note))
            start = end + 1
    return rows


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("variants", "fields"):
        fail("usage: check_chip_variant_csv.py variants|fields")

    classes, main_class = load_classes()
    idf_chips = set(os.listdir(IDF_SOC))
    first = ["esp32", "esp32s2", "esp32s3"]
    chips = sorted(c for c in main_class if c.startswith("esp32") and c in idf_chips)
    chips = [c for c in first if c in chips] + [c for c in chips if c not in first]

    if mode == "variants":
        print("chip\tname\tcondition")
    else:
        print("chip\tkey\tblock\tbit_start\tbit_count\tvalue_shift\tidf_field\tnote")
    for chip in chips:
        consts, methods = build_chip(classes, main_class[chip])
        if "get_chip_description" not in methods:
            fail(f"{chip}: get_chip_description() not found")
        fields = probe_chip(chip, consts, methods)
        dims, rows = build_variants(chip, consts, methods, fields)
        verify(chip, consts, methods, fields, dims, rows)

        if mode == "variants":
            for name, rect in rows:
                print(f"{chip}\t{name}\t{format_condition(fields, dims, rect)}")
        else:
            for row in field_rows(chip, fields, dims, load_idf_fields(chip)):
                print("\t".join(str(v) for v in row))


if __name__ == "__main__":
    main()
