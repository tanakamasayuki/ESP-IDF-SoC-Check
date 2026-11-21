<?php
// チップ概要の集計
//  - esp-idf-master/components/esp_hw_support/port/<chip>/chip_info.c : コア数, 機能フラグ (CHIP_FEATURE_*), パッケージごとの分岐
//  - esp-idf-master/components/soc/<chip>/include/soc/efuse_defs.h    : パッケージ品種 (EFUSE_*PKG*)
//  - esp-idf-master/components/soc/<chip>/include/soc/Kconfig.soc_caps.in : GPIO 数

require_once __DIR__ . '/pins_lib.php';

const CHIP_FEATURES = array('WIFI_BGN', 'BT', 'BLE', 'IEEE802154', 'EMB_FLASH', 'EMB_PSRAM');

function feature_names($text){
	preg_match_all('/CHIP_FEATURE_(\w+)/', $text, $m);
	return $m[1];
}

// efuse_defs.h のパッケージ定義: 定義名 => [id, name, note]
function parse_efuse_packages($chip){
	$path = IDF_DIR . "/components/soc/$chip/include/soc/efuse_defs.h";
	$pkgs = array();
	if(!file_exists($path)){
		return $pkgs;
	}
	foreach(explode("\n", file_get_contents($path)) as $line){
		if(preg_match('/^\s*#define\s+(EFUSE_(?:RD_CHIP_VER_PKG|PKG_VERSION)_(\w+))\s+(\d+)\s*(.*)$/', $line, $m)){
			$note = trim(preg_replace('#^(//|/\*)|\*/$#', '', trim($m[4])));
			$pkgs[$m[1]] = array('id' => (int)$m[3], 'name' => $m[2], 'note' => $note);
		}
	}
	return $pkgs;
}

function parse_chip_info($chip){
	$path = IDF_DIR . "/components/esp_hw_support/port/$chip/chip_info.c";
	if(!file_exists($path)){
		return null;
	}
	$src = file_get_contents($path);

	preg_match_all('/->cores\s*=\s*(\d+)/', $src, $m);
	$cores = array_unique($m[1]);
	sort($cores);

	$base = array();
	if(preg_match('/->features\s*=\s*([^;]*);/', $src, $m)){
		$base = feature_names($m[1]);
	}

	$packages = parse_efuse_packages($chip);
	$variants = array();
	foreach($packages as $def => $p){
		$variants[$def] = array('id' => $p['id'], 'name' => $p['name'], 'note' => $p['note'], 'features' => array());
	}

	// if (条件) { features |= ... } : 条件にパッケージ定義があれば品種依存, 無ければ eFuse 依存
	$optional = array();
	if(preg_match_all('/if\s*\(((?:[^(){}]|\([^()]*\))*)\)\s*\{([^{}]*)\}/s', $src, $ms, PREG_SET_ORDER)){
		foreach($ms as $m){
			if(!preg_match('/->features\s*\|=\s*([^;]*);/', $m[2], $f)){
				continue;
			}
			$features = feature_names($f[1]);
			preg_match_all('/EFUSE_\w*PKG\w*/', $m[1], $defs);
			if(count($defs[0])){
				foreach($defs[0] as $def){
					if(isset($variants[$def])){
						$variants[$def]['features'] = array_merge($variants[$def]['features'], $features);
					}
				}
			} else {
				$optional = array_merge($optional, $features);
			}
		}
	}

	// switch (pkg_ver) { case N: // 品種名 ... features |= ... } (ESP32-S2)
	$pending = array();
	foreach(explode("\n", $src) as $line){
		if(preg_match('/^\s*case\s+(\d+)\s*:\s*(?:\/\/\s*(.*))?$/', $line, $m)){
			$key = 'case' . $m[1];
			$name = isset($m[2]) ? trim($m[2]) : '';
			$variants[$key] = array('id' => (int)$m[1], 'name' => $name, 'note' => '', 'features' => array());
			$pending[] = $key;
		} elseif(count($pending) && preg_match('/->features\s*\|=\s*([^;]*);/', $line, $f)){
			foreach($pending as $key){
				$variants[$key]['features'] = array_merge($variants[$key]['features'], feature_names($f[1]));
			}
		} elseif(preg_match('/^\s*(break\s*;|default\s*:)/', $line)){
			$pending = array();
		}
	}

	return array(
		'cores' => $cores,
		'base' => $base,
		'optional' => array_values(array_unique($optional)),
		'variants' => array_values($variants),
	);
}

function parse_gpio_count($chip){
	$path = IDF_DIR . "/components/soc/$chip/include/soc/Kconfig.soc_caps.in";
	if(file_exists($path) && preg_match('/config SOC_GPIO_PIN_COUNT\s+int\s+default\s+(\d+)/', file_get_contents($path), $m)){
		return $m[1];
	}
	return '';
}

// チップ行と品種行を返す。機能の値: y = あり / efuse = eFuse 設定による / variant = 品種による
function collect_chips(){
	$chips = array();
	foreach(glob(IDF_DIR . "/components/esp_hw_support/port/*/chip_info.c") as $path){
		$chip = basename(dirname($path));
		if(is_dir(IDF_DIR . "/components/soc/$chip/include/soc") && $chip !== 'linux'){
			$chips[] = $chip;
		}
	}

	$result = array();
	foreach(chip_order($chips) as $chip){
		$info = parse_chip_info($chip);
		if($info === null){
			continue;
		}
		$features = array();
		foreach(CHIP_FEATURES as $f){
			$features[$f] = '';
			foreach($info['variants'] as $v){
				if(in_array($f, $v['features'])) $features[$f] = 'variant';
			}
			if(in_array($f, $info['optional'])) $features[$f] = 'efuse';
			if(in_array($f, $info['base'])) $features[$f] = 'y';
		}
		$variants = array();
		foreach($info['variants'] as $v){
			$vf = array();
			foreach(CHIP_FEATURES as $f){
				$vf[$f] = in_array($f, $v['features']) ? 'y' : '';
			}
			$v['features'] = $vf;
			$variants[] = $v;
		}
		$result[$chip] = array(
			'cores' => implode('/', $info['cores']),
			'gpio_count' => parse_gpio_count($chip),
			'features' => $features,
			'variants' => $variants,
		);
	}
	return $result;
}
