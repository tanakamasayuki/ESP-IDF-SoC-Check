<?php
require __DIR__ . '/chips_lib.php';
$data = collect_chips();
function h($s){ return htmlspecialchars($s, ENT_QUOTES, 'UTF-8'); }
// check_chip_variant_csv.py の出力 (esptool の型番・機能判定と eFuse のビット位置)
$variant_names = read_tsv(__DIR__ . '/chip_variants.csv', 3);
$esptool_features = read_tsv(__DIR__ . '/chip_features.csv', 3);
$efuse_fields = read_tsv(__DIR__ . '/chip_efuse_fields.csv', 8);
$psram_interfaces = load_psram_interfaces();
$labels = array('WIFI_BGN' => 'Wi-Fi', 'BT' => 'BT Classic', 'BLE' => 'BLE', 'IEEE802154' => 'IEEE 802.15.4', 'EMB_FLASH' => 'Embedded flash (esp_chip_info)', 'EMB_PSRAM' => 'Embedded PSRAM (esp_chip_info)');
?>
<!DOCTYPE html>
<html>
  <head>
    <meta charset="UTF-8">
    <title>ESP32 Chip Table</title>

    <link rel="stylesheet" href="https://stackpath.bootstrapcdn.com/bootstrap/4.3.1/css/bootstrap.min.css" integrity="sha384-ggOyR0iXCbMQv3Xipma34MD+dH/1fQ784/j6cY/iJTQUOhcWr7x9JvoRxT2MZw1T" crossorigin="anonymous">
    <script type="text/javascript" src="https://ajax.googleapis.com/ajax/libs/jquery/1.12.4/jquery.min.js"></script>
    <script type="text/javascript" src="https://cdnjs.cloudflare.com/ajax/libs/jquery.tablesorter/2.31.0/js/jquery.tablesorter.combined.min.js"></script>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/jquery.tablesorter/2.31.0/css/theme.default.min.css">
    <style>
      body { padding: 16px; }
      table.tablesorter { width: auto; }
      td.v-y { background-color: #d9f0d3 !important; }
      td.v-efuse, td.v-variant { background-color: #fff3c4 !important; }
    </style>
    <script>
    $(document).ready(function() {
      $('table').tablesorter({ widthFixed: false, widgets: ['filter', 'stickyHeaders'] });
    });
    </script>
  </head>

  <body>
    <h1>ESP32 Chip Table</h1>
    <p>
      Source: ESP-IDF master <code>components/esp_hw_support/port/&lt;chip&gt;/chip_info.c</code> (what <code>esp_chip_info()</code> reports),
      <code>components/soc/&lt;chip&gt;/include/soc/efuse_defs.h</code> (package IDs),
      and <code>SOC_GPIO_PIN_COUNT</code>.
      Variant names come from esptool master <code>esptool/targets/&lt;chip&gt;.py</code>.
      CSV: <a href="chips.csv">chips.csv</a>, <a href="chip_variants.csv">chip_variants.csv</a>, <a href="chip_features.csv">chip_features.csv</a>, <a href="chip_efuse_fields.csv">chip_efuse_fields.csv</a> / SoC caps: <a href="soc.html">soc.html</a> / GPIO pins: <a href="pins.html">pins.html</a>
    </p>
    <p>
      y = always / efuse = depends on eFuse settings / variant = depends on package variant (see below).
      The Wi-Fi flag is <code>CHIP_FEATURE_WIFI_BGN</code> and does not tell the Wi-Fi generation.
      GPIO count is the number of GPIO numbers, not the number of pins led out.
      <code>esp_chip_info()</code> does not report every in-package memory (e.g. ESP32-S3 PSRAM);
      the "by eFuse" columns list what esptool detects from eFuse values, with the value name in parentheses
      (details in <a href="#features">Features</a>).
    </p>
    <p>
      PSRAM interface by capacity describes in-package PSRAM, keyed by chip and capacity.
      Quad = 4 data lines; Octal = 8; Hex = 16. Unknown = interface not verified for that capacity.
      This column includes datasheet capacities that esptool does not decode, and esptool capacities
      not listed in the datasheet; it does not imply that every capacity code is a shipping product.
      See <a href="#psram-interfaces">sources and qualifications</a> or <a href="psram_interfaces.csv">psram_interfaces.csv</a>.
    </p>

    <h2>Chips</h2>
    <table class="tablesorter">
      <thead><tr>
        <th>chip</th><th>cores</th><th>GPIO count</th>
<?php foreach($labels as $label){ echo '        <th>' . h($label) . "</th>\n"; } ?>
        <th>Embedded flash by eFuse (esptool)</th>
        <th>Embedded PSRAM by eFuse (esptool)</th>
        <th>PSRAM interface by capacity</th>
      </tr></thead>
      <tbody>
<?php
foreach($data as $chip => $info){
	echo '        <tr><td>' . h($chip) . '</td><td>' . h($info['cores']) . '</td><td>' . h($info['gpio_count']) . '</td>';
	foreach($info['features'] as $v){
		echo '<td class="v-' . h($v) . '">' . h($v) . '</td>';
	}
	echo '<td>' . h($info['flash_by_efuse']) . '</td><td>' . h($info['psram_by_efuse']) . '</td>';
	echo '<td>' . str_replace('; ', '<br>', h($info['psram_interface_by_capacity'])) . '</td>';
	echo "</tr>\n";
}
?>
      </tbody>
    </table>

    <h2 id="variant-names">Variant names (esptool)</h2>
    <p>
      Lookup table in both directions: name &rarr; condition, and values &rarr; name (conditions never overlap;
      a combination that matches no row is "unknown" to esptool).
      The names are what esptool's <code>get_chip_description()</code> reports.
      For chips whose name is composed from temperature grade, flash and PSRAM capacity
      (C5, C61, H2, H21, H4, S31), all combinations are listed; not all of them exist as products.
      Where each value is read from is listed in <a href="#efuse-fields">eFuse fields</a>.
      <code>revision</code> is major.minor; an omitted value means "any".
    </p>
    <table class="tablesorter">
      <thead><tr>
        <th class="filter-select filter-exact">chip</th><th>name</th><th>condition</th>
      </tr></thead>
      <tbody>
<?php
foreach($variant_names as $v){
	echo '        <tr><td>' . h($v[0]) . '</td><td>' . h($v[1]) . '</td><td>' . h($v[2]) . "</td></tr>\n";
}
?>
      </tbody>
    </table>

    <h2 id="features">Features (esptool)</h2>
    <p>
      What esptool's <code>get_chip_features()</code> reports, one row per feature, with the condition that makes it appear.
      An empty condition means "always". "Embedded Flash 8MB (XMC)" is split into the capacity and a vendor row.
      This is where in-package flash / PSRAM capacity can be told apart when the package ID is the same
      (e.g. ESP32-S3R8: <code>psram_cap=1</code>).
    </p>
    <table class="tablesorter">
      <thead><tr>
        <th class="filter-select filter-exact">chip</th><th>feature</th><th>condition</th><th>PSRAM interface</th>
      </tr></thead>
      <tbody>
<?php
foreach($esptool_features as $v){
	echo '        <tr><td>' . h($v[0]) . '</td><td>' . h($v[1]) . '</td><td>' . h($v[2]) . '</td>';
	echo '<td>' . h(psram_feature_interface($psram_interfaces, $v[0], $v[1])) . "</td></tr>\n";
}
?>
      </tbody>
    </table>

    <h2 id="psram-interfaces">In-package PSRAM interfaces (datasheet references)</h2>
    <p>Manually verified on 2026-11-22. Unknown entries require further documentation; capacities are nominal, before any ECC reservation.</p>
    <table class="tablesorter">
      <thead><tr>
        <th class="filter-select filter-exact">chip</th><th>PSRAM capacity (MB)</th><th class="filter-select">interface</th><th>source</th><th>note</th>
      </tr></thead>
      <tbody>
<?php
foreach($psram_interfaces as $chip => $sizes){
	foreach($sizes as $size => $info){
		$source = h($info['source']);
		if($info['source_url'] !== '') $source = '<a href="' . h($info['source_url']) . '">' . $source . '</a>';
		echo '        <tr><td>' . h($chip) . '</td><td>' . $size . '</td><td>' . h($info['interface']) . '</td><td>' . $source . '</td><td>' . h($info['note']) . "</td></tr>\n";
	}
}
?>
      </tbody>
    </table>

    <h2 id="efuse-fields">eFuse fields used in the conditions</h2>
    <p>
      Bit positions of the values above, extracted from esptool's read functions and matched against the
      ESP-IDF eFuse table (<code>components/efuse/&lt;chip&gt;/esp_efuse_table.csv</code>, column "ESP-IDF field").
      value = sum of each row's bits shifted left by "value shift" (a value split over several rows has several rows).
      In ESP-IDF, read a field with <code>esp_efuse_read_field_blob(ESP_EFUSE_&lt;FIELD&gt;, &amp;v, bit_count)</code>,
      or the revision with <code>efuse_hal_chip_revision()</code> (major * 100 + minor);
      on a host PC, <code>espefuse summary</code> prints the same fields.
      Rows marked "non-linear" need the mapping in the note (ESP32 major revision).
      Value names are esptool's read functions (<code>get_flash_cap()</code> &rarr; <code>flash_cap</code>), or the
      lower-cased ESP-IDF field name where esptool reads the bits directly.
      Every generation run checks, for all bit patterns of these fields, that looking up the name and the features through these
      tables gives the same result as esptool.
    </p>
    <table class="tablesorter">
      <thead><tr>
        <th class="filter-select filter-exact">chip</th><th class="filter-select">value</th><th>block</th><th>bit start</th><th>bit count</th><th>value shift</th><th>ESP-IDF field</th><th>note</th>
      </tr></thead>
      <tbody>
<?php
foreach($efuse_fields as $f){
	echo '        <tr>';
	foreach($f as $v){
		echo '<td>' . h($v) . '</td>';
	}
	echo "</tr>\n";
}
?>
      </tbody>
    </table>

    <h2>Package IDs (ESP-IDF)</h2>
    <p>Only chips whose package IDs are defined in ESP-IDF are listed. Feature columns show what the variant adds.</p>
    <table class="tablesorter">
      <thead><tr>
        <th class="filter-select filter-exact">chip</th><th>variant</th><th>package ID (eFuse)</th><th>Embedded flash</th><th>Embedded PSRAM</th><th>note</th>
      </tr></thead>
      <tbody>
<?php
foreach($data as $chip => $info){
	foreach($info['variants'] as $v){
		echo '        <tr><td>' . h($chip) . '</td><td>' . h($v['name']) . '</td><td>' . $v['id'] . '</td>';
		foreach(array('EMB_FLASH', 'EMB_PSRAM') as $f){
			echo '<td class="v-' . h($v['features'][$f]) . '">' . h($v['features'][$f]) . '</td>';
		}
		echo '<td>' . h($v['note']) . "</td></tr>\n";
	}
}
?>
      </tbody>
    </table>
  </body>
</html>
