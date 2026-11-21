<?php
// GPIO ピン情報の集計
//  - esp-idf-master/docs/en/api-reference/peripherals/gpio/<chip>.inc : GPIOごとのアナログ機能/RTC(LP) GPIO/制限コメント
//  - esp-idf-master/components/soc/<chip>/include/soc/uart_pins.h     : UART0 TXD/RXD
//  - strapping.csv (手動管理)                                          : ストラッピングピン

const IDF_DIR = "esp-idf-master";

function chip_order($chips){
	$first = array('esp32', 'esp32s2', 'esp32s3');
	$rest = array_values(array_diff($chips, $first));
	sort($rest);
	return array_merge(array_values(array_intersect($first, $chips)), $rest);
}

// RST list-table と note を読む
function parse_gpio_doc($path){
	$lines = explode("\n", file_get_contents($path));
	$rows = array();
	$notes = array();
	$mode = "";
	foreach($lines as $line){
		$line = rtrim($line);
		if(preg_match('/^\.\. list-table::/', $line)){ $mode = "table"; continue; }
		if(preg_match('/^\.\. note::/i', $line)){ $mode = "note"; continue; }
		if($line === '---'){ $mode = ""; continue; }
		if($mode === "table"){
			if(preg_match('/^\s+\* -\s*(.*)$/', $line, $m)){
				$rows[] = array(trim($m[1]));
			} elseif(preg_match('/^\s+-\s*(.*)$/', $line, $m) && count($rows)){
				$rows[count($rows) - 1][] = trim($m[1]);
			} elseif(preg_match('/^\S/', $line)){
				$mode = "";
			}
		} elseif($mode === "note"){
			if(preg_match('/^\s+- (.*)$/', $line, $m)){
				$notes[] = trim($m[1]);
			} elseif(preg_match('/^\s+(\S.*)$/', $line, $m) && count($notes)){
				$notes[count($notes) - 1] .= " " . trim($m[1]);
			} elseif(preg_match('/^\S/', $line)){
				$mode = "";
			}
		}
	}
	if(!count($rows)){
		return null;
	}

	// 見出し行から列の位置を決める (チップによって列構成が異なる)
	$header = array_shift($rows);
	$col = array('analog' => -1, 'rtc' => -1, 'comment' => -1);
	foreach($header as $i => $h){
		if(stripos($h, 'Analog') !== false) $col['analog'] = $i;
		elseif(preg_match('/(RTC|LP) GPIO/i', $h)) $col['rtc'] = $i;
		elseif(stripos($h, 'Comment') !== false) $col['comment'] = $i;
	}

	$gpios = array();
	foreach($rows as $row){
		if(!preg_match('/^GPIO(\d+)$/', $row[0], $m)){
			continue;
		}
		$item = array();
		foreach($col as $key => $i){
			$item[$key] = ($i >= 0 && isset($row[$i])) ? $row[$i] : "";
		}
		$gpios[(int)$m[1]] = $item;
	}
	ksort($gpios);
	return array('gpios' => $gpios, 'notes' => $notes);
}

function parse_uart0_pins($chip){
	$path = IDF_DIR . "/components/soc/$chip/include/soc/uart_pins.h";
	$pins = array();
	if(!file_exists($path)){
		return $pins;
	}
	$src = file_get_contents($path);
	foreach(array('TXD', 'RXD') as $sig){
		if(preg_match('/#define\s+U0' . $sig . '_GPIO_NUM\s+\(?\s*(\d+)\s*\)?/', $src, $m)){
			$pins[(int)$m[1]] = 'U0' . $sig;
		}
	}
	return $pins;
}

function load_strapping($path){
	$data = array();
	$fp = fopen($path, 'r');
	$header = null;
	while(($row = fgetcsv($fp, 0, ',', '"', '')) !== false){
		if($row[0] === null || $row[0] === '' || $row[0][0] === '#'){
			continue;
		}
		if($header === null){
			$header = $row;
			continue;
		}
		$item = array_combine($header, array_pad($row, count($header), ''));
		$data[$item['chip']][(int)$item['gpio']] = $item;
	}
	fclose($fp);
	return $data;
}

// RST の記法を素のテキストにする
function rst_to_text($text, $chip){
	$text = str_replace('{IDF_TARGET_NAME}', strtoupper(str_replace('esp', 'ESP', $chip)), $text);
	$text = preg_replace('/\s*\[`PDF <[^>]*>`__\]/', '', $text);
	$text = preg_replace('/:ref:`([^`<]*?)\s*<[^>]*>`/', '$1', $text);
	$text = preg_replace('/`([^`<]*?)\s*<[^>]*>`_+/', '$1', $text);
	$text = str_replace(array('*', '`'), '', $text);
	return $text;
}

// 用途の分類 (HTML の色分けと CSV の usage 列に使う)
function classify($item){
	$tags = array();
	if($item['strapping'] !== '') $tags[] = 'STRAP';
	if(strpos($item['comment'], 'SPI0/1') !== false) $tags[] = 'FLASH/PSRAM';
	if(preg_match('/USB-(Serial-)?JTAG/', $item['comment'])) $tags[] = 'USB-JTAG';
	elseif(strpos($item['comment'], 'JTAG') !== false) $tags[] = 'JTAG';
	if($item['uart0'] !== '') $tags[] = 'UART0';
	if(strpos($item['comment'], 'GPI') !== false && strpos($item['comment'], 'GPIO') === false) $tags[] = 'INPUT-ONLY';
	if(preg_match('/ADC\d/', $item['analog'])) $tags[] = 'ADC';
	return $tags;
}

function collect_pins(){
	$strapping = load_strapping(__DIR__ . '/strapping.csv');
	$docs = array();
	foreach(glob(IDF_DIR . "/docs/en/api-reference/peripherals/gpio/*.inc") as $path){
		$docs[basename($path, '.inc')] = $path;
	}

	$result = array();
	foreach(chip_order(array_keys($docs)) as $chip){
		$doc = parse_gpio_doc($docs[$chip]);
		if($doc === null){
			continue;
		}
		$uart0 = parse_uart0_pins($chip);
		$pins = array();
		foreach($doc['gpios'] as $gpio => $item){
			$s = isset($strapping[$chip][$gpio]) ? $strapping[$chip][$gpio] : null;
			$item['uart0'] = isset($uart0[$gpio]) ? $uart0[$gpio] : '';
			$item['strapping'] = $s ? $s['function'] : '';
			$item['strapping_default'] = $s ? $s['default'] : '';
			$item['strapping_confidence'] = $s ? $s['confidence'] : '';
			$item['strapping_verified'] = $s ? $s['verified'] : '';
			$item['strapping_note'] = $s ? $s['note'] : '';
			$item['usage'] = classify($item);
			$pins[$gpio] = $item;
		}
		$notes = array();
		foreach($doc['notes'] as $note){
			$notes[] = rst_to_text($note, $chip);
		}
		$result[$chip] = array(
			'pins' => $pins,
			'notes' => $notes,
			'strapping_registered' => isset($strapping[$chip]),
		);
	}
	return $result;
}
