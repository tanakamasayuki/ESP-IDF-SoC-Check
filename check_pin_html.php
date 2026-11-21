<?php
require __DIR__ . '/pins_lib.php';
$data = collect_pins();
function h($s){ return htmlspecialchars($s, ENT_QUOTES, 'UTF-8'); }
?>
<!DOCTYPE html>
<html>
  <head>
    <meta charset="UTF-8">
    <title>ESP32 GPIO Pin Table</title>

    <link rel="stylesheet" href="https://stackpath.bootstrapcdn.com/bootstrap/4.3.1/css/bootstrap.min.css" integrity="sha384-ggOyR0iXCbMQv3Xipma34MD+dH/1fQ784/j6cY/iJTQUOhcWr7x9JvoRxT2MZw1T" crossorigin="anonymous">
    <script type="text/javascript" src="https://ajax.googleapis.com/ajax/libs/jquery/1.12.4/jquery.min.js"></script>
    <script type="text/javascript" src="https://cdnjs.cloudflare.com/ajax/libs/jquery.tablesorter/2.31.0/js/jquery.tablesorter.combined.min.js"></script>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/jquery.tablesorter/2.31.0/css/theme.default.min.css">
    <style>
      body { padding: 16px; }
      .tag { display: inline-block; padding: 0 6px; margin: 1px; border-radius: 3px; font-size: 85%; white-space: nowrap; }
      .tag-STRAP { background: #ffe08a; }
      .tag-FLASH-PSRAM { background: #f5a3a3; }
      .tag-JTAG, .tag-USB-JTAG { background: #b9d7f7; }
      .tag-UART0 { background: #c9e9c2; }
      .tag-INPUT-ONLY { background: #ddd; }
      .tag-ADC { background: #e3d2f5; }
      .conf-low { color: #c00; font-weight: bold; }
      .conf-medium { color: #b60; }
      table.tablesorter tbody tr.avoid td { background-color: #fdecec; }
      table.tablesorter tbody tr.caution td { background-color: #fff8e1; }
      .notes li { margin-bottom: 4px; }
    </style>
    <script>
    $(document).ready(function() {
      $('#pins').tablesorter({
        widthFixed: false,
        widgets: ['filter', 'stickyHeaders'],
        widgetOptions: { filter_ignoreCase: true }
      });
    });
    </script>
  </head>

  <body>
    <h1>ESP32 GPIO Pin Table</h1>
    <p>
      Source: ESP-IDF master <code>docs/en/api-reference/peripherals/gpio/&lt;chip&gt;.inc</code>,
      <code>components/soc/&lt;chip&gt;/include/soc/uart_pins.h</code>,
      and manually maintained <a href="strapping.csv">strapping.csv</a> (from datasheets).
      CSV: <a href="pins.csv">pins.csv</a> / SoC caps: <a href="soc.html">soc.html</a>
    </p>
    <p>
      <span class="tag tag-FLASH-PSRAM">FLASH/PSRAM</span> SPI0/1 (avoid)
      <span class="tag tag-STRAP">STRAP</span> strapping pin
      <span class="tag tag-JTAG">JTAG</span> <span class="tag tag-USB-JTAG">USB-JTAG</span> debug
      <span class="tag tag-UART0">UART0</span> download / console
      <span class="tag tag-INPUT-ONLY">INPUT-ONLY</span>
      <span class="tag tag-ADC">ADC</span>
      &nbsp; Strapping confidence: high = datasheet / <span class="conf-medium">medium</span> = pre-release datasheet / <span class="conf-low">low</span> = no datasheet (esptool docs only)
    </p>

    <table id="pins" class="tablesorter">
      <thead><tr>
        <th class="filter-select filter-exact">chip</th>
        <th>GPIO</th>
        <th>usage</th>
        <th>analog</th>
        <th>RTC / LP GPIO</th>
        <th>comment (docs)</th>
        <th>UART0</th>
        <th>strapping</th>
        <th>default</th>
        <th>confidence</th>
      </tr></thead>
      <tbody>
<?php
foreach($data as $chip => $info){
	foreach($info['pins'] as $gpio => $item){
		$usage = $item['usage'];
		$class = '';
		if(in_array('FLASH/PSRAM', $usage)) $class = 'avoid';
		elseif(array_intersect(array('STRAP', 'JTAG', 'USB-JTAG', 'UART0'), $usage)) $class = 'caution';
		$tags = '';
		foreach($usage as $t){
			$tags .= '<span class="tag tag-' . str_replace('/', '-', $t) . '">' . h($t) . '</span>';
		}
		$strap = h($item['strapping']);
		if($item['strapping_note'] !== '') $strap .= '<br><small>' . h($item['strapping_note']) . '</small>';
		$conf = $item['strapping_confidence'];
		if($item['strapping_verified'] !== '') $conf .= ' (verified ' . $item['strapping_verified'] . ')';
		echo '        <tr class="' . $class . '">';
		echo '<td>' . h($chip) . '</td>';
		echo '<td>' . $gpio . '</td>';
		echo '<td>' . $tags . '</td>';
		echo '<td>' . h($item['analog']) . '</td>';
		echo '<td>' . h($item['rtc']) . '</td>';
		echo '<td>' . h($item['comment']) . '</td>';
		echo '<td>' . h($item['uart0']) . '</td>';
		echo '<td>' . $strap . '</td>';
		echo '<td>' . h($item['strapping_default']) . '</td>';
		echo '<td class="conf-' . h($item['strapping_confidence']) . '">' . h($conf) . '</td>';
		echo "</tr>\n";
	}
}
?>
      </tbody>
    </table>

    <h2>Notes (from ESP-IDF docs)</h2>
<?php
foreach($data as $chip => $info){
	echo '    <h4 id="notes-' . h($chip) . '">' . h($chip) . "</h4>\n";
	echo "    <ul class=\"notes\">\n";
	if(!$info['strapping_registered']){
		echo "      <li><b>Strapping pins are not registered in strapping.csv for this chip.</b></li>\n";
	}
	foreach($info['notes'] as $note){
		echo '      <li>' . h($note) . "</li>\n";
	}
	echo "    </ul>\n";
}
?>
  </body>
</html>
