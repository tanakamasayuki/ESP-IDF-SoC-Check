#!/usr/bin/env python3
"""チップの型番・機能と、その判定に使う eFuse ビット位置の表を esptool の判定ロジックから作る。

次の 3 ファイルを書き出す:
  chip_variants.csv      型番 <-> 値の条件          (esptool の get_chip_description())
  chip_features.csv      機能 <-> 値の条件          (esptool の get_chip_features())
  chip_efuse_fields.csv  値   <-> eFuse のブロック/ビット位置

esptool-master/esptool/targets/<chip>.py のクラス定義を ast で読み、必要な関数だけを取り出して
偽の eFuse メモリの上で実行する。esptool 本体は import しないので依存パッケージは不要。

出力する表だけで「eFuse のビット -> 値 -> 型番/機能」が esptool と同じ結果になることを、
全ビットパターンで検証してから出力する (合わなければ異常終了)。
"""
import ast
import itertools
import os
import re
import sys

ESPTOOL_TARGETS = "esptool-master/esptool/targets"
IDF_SOC = "esp-idf-master/components/soc"
IDF_EFUSE = "esp-idf-master/components/efuse"

# esptool の読み出し関数名 (get_ を除く) -> 表での値の名前
RENAMES = {"major_chip_version": "major_rev", "minor_chip_version": "minor_rev"}
# 読み出し関数が使ったベースアドレス定数 -> eFuse ブロック名
BLOCK_CONSTS = {"EFUSE_RD_REG_BASE": "EFUSE_BLK0", "EFUSE_BLOCK1_ADDR": "EFUSE_BLK1", "EFUSE_BLOCK2_ADDR": "EFUSE_BLK2"}
# (チップ, アドレス) -> (ブロック名, ブロック先頭のアドレス)。実行中に記録する
ADDR_BLOCK = {}


def fail(message):
    print("check_chip_variant_csv.py: " + message, file=sys.stderr)
    sys.exit(1)


def getter_key(name):
    return RENAMES.get(name[4:], name[4:])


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


class NewInput(Exception):
    pass


class FakeChip:
    """esptool の関数を偽の eFuse メモリの上で動かす。

    overrides を渡すと、get_xxx() はメモリを読まずに overrides[関数名] を返す
    (無ければ NewInput)。overrides が None なら全部の関数を本物のままメモリの上で動かす。
    """

    def __init__(self, chip, consts, methods, memory=None, background=0, overrides=None):
        self._chip = chip
        self._consts = consts
        self._methods = methods
        self._memory = memory or {}
        self._background = background
        self._overrides = overrides
        self._base = None
        self.reads = []

    def __getattr__(self, name):
        if name in self._methods:
            if self._overrides is not None and name.startswith("get_"):
                return lambda: self._override(name)
            return lambda *args: self._methods[name](self, *args)
        if name in self._consts:
            if name in BLOCK_CONSTS:
                self._base = (BLOCK_CONSTS[name], self._consts[name])  # 直後の read_reg がどのブロックか
            return self._consts[name]
        raise AttributeError(f"{self._chip}: unsupported access self.{name}")

    def _override(self, name):
        if name not in self._overrides:
            raise NewInput(name)
        return self._overrides[name]

    def read_reg(self, addr, *args):
        self.reads.append(addr)
        if self._base is not None and 0 <= addr - self._base[1] < 4 * 8:
            ADDR_BLOCK[(self._chip, addr)] = self._base
        self._base = None
        return self._memory.get(addr, self._background)

    def read_efuse(self, word):
        if "read_efuse" in self._methods:
            return self._methods["read_efuse"](self, word)
        return self.read_reg(self._consts["EFUSE_RD_REG_BASE"] + 4 * word)


def locate(chip, addr, bit):
    """レジスタのアドレスとビット -> (ブロック名, ブロック内のビット位置)"""
    if (chip, addr) in ADDR_BLOCK:
        block, base = ADDR_BLOCK[(chip, addr)]
        return block, (addr - base) * 8 + bit
    return f"register 0x{addr:08X}", bit


def memory_of(bit_values):
    """[(bits, 生の値)] -> {アドレス: ワード}"""
    memory = {}
    for bits, raw in bit_values:
        for i, (addr, bit) in enumerate(bits):
            if raw >> i & 1:
                memory[addr] = memory.get(addr, 0) | 1 << bit
    return memory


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


def idf_names(idf_fields, block, bit_start, count=1):
    return [n for n, b, s, c in idf_fields if b == block and s < bit_start + count and bit_start < s + c]


# ---------------------------------------------------------------- 値の読み出し位置を割り出す

class Chip:
    def __init__(self, name, consts, methods):
        self.name = name
        self.consts = consts
        self.methods = methods
        self.idf_fields = load_idf_fields(name)
        self.fields = {}  # 値の名前 -> {bits, table, getter}

    def run(self, func, memory=None, background=0, overrides=None):
        fake = FakeChip(self.name, self.consts, self.methods, memory, background, overrides)
        return self.methods[func](fake), fake.reads

    def probe_getter(self, getter):
        """読み出し関数が見ているビットを 1 つずつ反転させて調べ、全ビットパターンでの結果を記録する。"""
        key = getter_key(getter)
        if key in self.fields:
            return key
        ones = 0xFFFFFFFF
        base0, reads0 = self.run(getter)
        base1, reads1 = self.run(getter, background=ones)
        found = []
        for addr in sorted(set(reads0 + reads1)):
            for bit in range(32):
                low = self.run(getter, {addr: 1 << bit})[0]
                high = self.run(getter, {addr: ones ^ (1 << bit)}, ones)[0]
                if low != base0 or high != base1:
                    # 結果への重みが小さいビットを下位にする (重みが分からないものはアドレス順)
                    weight = low if isinstance(low, int) and not isinstance(low, bool) and low else 1 << 62
                    found.append((weight, addr, bit))
        bits = [(addr, bit) for _, addr, bit in sorted(found)]
        if len(bits) > 12:
            fail(f"{self.name}: {getter}() depends on {len(bits)} bits")
        table = {raw: self.run(getter, memory_of([(bits, raw)]))[0] for raw in range(1 << len(bits))}
        self.fields[key] = {"bits": bits, "table": table, "getter": getter}
        return key

    def add_direct(self, addr, bit):
        """関数が読み出し関数を通さず直接見ているビット。ESP-IDF の項目名を値の名前にする。"""
        block, pos = locate(self.name, addr, bit)
        names = idf_names(self.idf_fields, block, pos)
        key = names[0].lower() if names else f"{block.lower()}_bit{pos}"
        field = self.fields.setdefault(key, {"bits": [], "table": {}, "getter": None})
        if field["getter"] is not None:
            fail(f"{self.name}: '{key}' is read both directly and through {field['getter']}()")
        if (addr, bit) not in field["bits"]:
            field["bits"] = sorted(field["bits"] + [(addr, bit)])
            field["table"] = {raw: raw for raw in range(1 << len(field["bits"]))}
        return key

    def is_labeled(self, key):
        """結果が数値でない読み出し関数 (ベンダー名など)。条件は eFuse の生の値で書く。"""
        return any(not isinstance(v, int) or isinstance(v, bool) for v in self.fields[key]["table"].values())

    def values(self, key):
        """条件に書く値の候補。"""
        table = self.fields[key]["table"]
        return sorted(table) if self.is_labeled(key) else sorted(set(table.values()))

    def table_value(self, key, raw):
        """eFuse の生の値 -> 条件に書く値"""
        return raw if self.is_labeled(key) else self.fields[key]["table"][raw]


# ---------------------------------------------------------------- 関数の結果と条件を列挙する

def analyze(chip, func, normalize):
    """func の結果を決める値をすべて見つけ、全組み合わせでの結果を返す。

    戻り値: keys (値の名前), results = [(値の辞書, 結果のラベル集合), ...]
    """
    keys = []
    direct_addrs = set()
    while True:
        getters = [k for k in keys if chip.fields[k]["getter"]]
        directs = [k for k in keys if not chip.fields[k]["getter"]]
        try:
            # 直接読んでいるワードは、ほかの値のすべての組み合わせのもとでビットを反転させて調べる
            added = False
            before = {k: len(chip.fields[k]["bits"]) for k in directs}
            for combo in itertools.product(*(chip.values(k) for k in getters)):
                overrides = {chip.fields[k]["getter"]: (chip.fields[k]["table"][v] if chip.is_labeled(k) else v) for k, v in zip(getters, combo)}
                for background in (0, 0xFFFFFFFF):
                    base, reads = chip.run(func, background=background, overrides=overrides)
                    direct_addrs |= set(reads)
                    for addr in sorted(direct_addrs):
                        for bit in range(32):
                            out, reads = chip.run(func, {addr: background ^ (1 << bit)}, background, overrides)
                            direct_addrs |= set(reads)
                            if normalize(out) != normalize(base):
                                key = chip.add_direct(addr, bit)
                                if key not in keys:
                                    keys.append(key)
                                    added = True
            if added or any(len(chip.fields[k]["bits"]) != before[k] for k in directs):
                continue  # 値が増えたので、その組み合わせも含めて調べ直す

            results = []
            for combo in itertools.product(*(chip.values(k) for k in keys)):
                values = dict(zip(keys, combo))
                overrides = {chip.fields[k]["getter"]: (chip.fields[k]["table"][values[k]] if chip.is_labeled(k) else values[k]) for k in getters}
                memory = memory_of([(chip.fields[k]["bits"], values[k]) for k in directs])
                out, reads = chip.run(func, memory, 0, overrides)
                if set(reads) - direct_addrs:
                    direct_addrs |= set(reads)
                    raise NewInput(None)
                results.append((values, normalize(out)))
            return keys, results
        except NewInput as e:
            if e.args[0] is not None:
                key = chip.probe_getter(e.args[0])
                if key in keys:
                    fail(f"{chip.name}: {e.args[0]}() requested twice")
                keys.append(key)


def merge_revision(chip, keys, results):
    """major_rev と minor_rev を revision = (major, minor) の 1 項目にまとめる。"""
    if "major_rev" not in keys or "minor_rev" not in keys:
        return keys, {k: chip.values(k) for k in keys}, results
    dims = [k for k in keys if k not in ("major_rev", "minor_rev")] + ["revision"]
    full = {k: chip.values(k) for k in dims if k != "revision"}
    full["revision"] = sorted(itertools.product(chip.values("major_rev"), chip.values("minor_rev")))
    merged = []
    for values, labels in results:
        values = dict(values)
        values["revision"] = (values.pop("major_rev"), values.pop("minor_rev"))
        merged.append((values, labels))
    return dims, full, merged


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


def build_rows(dims, results):
    """[(ラベル, 条件の直積)]。ラベルは最初に現れた順。"""
    combos = {}
    for values, labels in results:
        for label in sorted(labels):  # 集合の順序に依存させない (出力を毎回同じにする)
            combos.setdefault(label, []).append(values)
    rows = []
    for label, values in combos.items():
        for rect in split_rectangles(dims, values):
            rows.append((label, rect))
    return rows


def format_revision(seen, full):
    first, last = full.index(seen[0]), full.index(seen[-1])
    if last - first + 1 != len(seen):
        return "revision=" + ",".join(f"v{a}.{b}" for a, b in seen)
    if first == 0:
        return "revision<v%d.%d" % full[last + 1]
    if last == len(full) - 1:
        return "revision>=v%d.%d" % seen[0]
    return "revision=v%d.%d..v%d.%d" % (seen[0] + seen[-1])


def format_condition(chip, dims, full, rect):
    """全範囲で成り立つ項目は省く。"""
    parts = []
    for d in dims:
        seen = [v for v in full[d] if v in rect[d]]
        if len(seen) == len(full[d]):
            continue
        if d == "revision":
            parts.append(format_revision(seen, full[d]))
            continue
        excluded = [v for v in full[d] if v not in rect[d]]
        op, shown = ("!=", excluded) if len(excluded) <= 2 and len(seen) > 2 else ("=", seen)
        text = d + op + ",".join(str(v) for v in shown)
        if chip.is_labeled(d):
            text += " (" + ",".join(str(chip.fields[d]["table"][v] or "none") for v in shown) + ")"
        parts.append(text)
    return "; ".join(parts)


def verify(chip, func, normalize, keys, dims, rows):
    """出力する表だけで引いた結果が、esptool を偽の eFuse メモリの上で動かした結果と一致するか全数確認する。"""
    for raws in itertools.product(*(range(1 << len(chip.fields[k]["bits"])) for k in keys)):
        memory = memory_of([(chip.fields[k]["bits"], raw) for k, raw in zip(keys, raws)])
        values = {k: chip.table_value(k, raw) for k, raw in zip(keys, raws)}
        if "revision" in dims:
            values["revision"] = (values.pop("major_rev"), values.pop("minor_rev"))
        expected = normalize(chip.run(func, memory)[0])
        found = [label for label, rect in rows if all(values[d] in rect[d] for d in dims)]
        if len(found) != len(set(found)) or set(found) != expected:
            fail(f"{chip.name}: {func}: table lookup {sorted(found)} != esptool {sorted(expected)} for {values}")


def tabulate(chip, func, normalize):
    keys, results = analyze(chip, func, normalize)
    dims, full, results = merge_revision(chip, keys, results)
    rows = build_rows(dims, results)
    verify(chip, func, normalize, keys, dims, rows)
    return keys, [(label, format_condition(chip, dims, full, rect)) for label, rect in rows]


# ---------------------------------------------------------------- 結果のラベル

def normalize_description(result):
    name = result.split(" (revision")[0]
    return set() if "?" in name or "unknown" in name.lower() else {name}


def normalize_features(result):
    """「Embedded Flash 8MB (XMC)」は容量とベンダーに分ける。Unknown は表に載せない。"""
    labels = set()
    for item in result:
        m = re.match(r"^((?:Unknown )?Embedded (Flash|PSRAM)[^()]*) \(([^()]*)\)$", item)
        if m:
            item = m.group(1)
            if m.group(3):
                labels.add(f"{m.group(2)} vendor {m.group(3)}")
        if "unknown" not in item.lower():
            labels.add(item)
    return labels


# ---------------------------------------------------------------- eFuse 項目表

def field_rows(chip, keys):
    """値の名前ごとに、連続するビットをまとめた行を返す。条件に使われ、検証を通った項目だけを出す。"""
    rows = []
    for key in keys:
        field = chip.fields[key]
        located = [locate(chip.name, addr, bit) for addr, bit in field["bits"]]
        linear = all(raw == value for raw, value in field["table"].items())
        if chip.is_labeled(key):
            note = "; ".join(f"{raw}={name}" for raw, name in sorted(field["table"].items()) if name)
        elif not linear:
            note = "non-linear: " + "; ".join(f"{raw}->{value}" for raw, value in sorted(field["table"].items()))
        else:
            note = ""
        start = 0
        while start < len(located):
            end = start
            while end + 1 < len(located) and located[end + 1] == (located[end][0], located[end][1] + 1):
                end += 1
            block, bit_start = located[start]
            count = end - start + 1
            names = idf_names(chip.idf_fields, block, bit_start, count)
            rows.append((chip.name, key, block, bit_start, count, start, ",".join(dict.fromkeys(names)), note))
            start = end + 1
    return rows


def main():
    classes, main_class = load_classes()
    idf_chips = set(os.listdir(IDF_SOC))
    first = ["esp32", "esp32s2", "esp32s3"]
    names = sorted(c for c in main_class if c.startswith("esp32") and c in idf_chips)
    names = [c for c in first if c in names] + [c for c in names if c not in first]

    variants = ["chip\tname\tcondition"]
    features = ["chip\tfeature\tcondition"]
    fields = ["chip\tkey\tblock\tbit_start\tbit_count\tvalue_shift\tidf_field\tnote"]
    for name in names:
        chip = Chip(name, *build_chip(classes, main_class[name]))
        for func in ("get_chip_description", "get_chip_features"):
            if func not in chip.methods:
                fail(f"{name}: {func}() not found")
        keys1, rows1 = tabulate(chip, "get_chip_description", normalize_description)
        keys2, rows2 = tabulate(chip, "get_chip_features", normalize_features)
        variants += [f"{name}\t{label}\t{condition}" for label, condition in rows1]
        features += [f"{name}\t{label}\t{condition}" for label, condition in rows2]
        fields += ["\t".join(str(v) for v in row) for row in field_rows(chip, list(dict.fromkeys(keys1 + keys2)))]

    for path, lines in (("chip_variants.csv", variants), ("chip_features.csv", features), ("chip_efuse_fields.csv", fields)):
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
