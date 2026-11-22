<?php

require __DIR__ . '/chips_lib.php';

// variant が空の行はチップ全体、variant がある行はパッケージ品種 (品種で増える機能だけ y)
// emb_flash / emb_psram は esp_chip_info() の値。flash_by_efuse / psram_by_efuse は esptool が eFuse から判定する値
echo "chip\tvariant\tpkg_id\tcores\tgpio_count\twifi\tbt\tble\tieee802154\temb_flash\temb_psram\tflash_by_efuse\tpsram_by_efuse\tpsram_interface_by_capacity\tnote\n";
foreach(collect_chips() as $chip => $info){
	echo $chip . "\t\t\t" . $info['cores'] . "\t" . $info['gpio_count'] . "\t" . implode("\t", $info['features']) . "\t" . $info['flash_by_efuse'] . "\t" . $info['psram_by_efuse'] . "\t" . $info['psram_interface_by_capacity'] . "\t\n";
	foreach($info['variants'] as $v){
		echo $chip . "\t" . $v['name'] . "\t" . $v['id'] . "\t\t\t" . implode("\t", $v['features']) . "\t\t\t\t" . $v['note'] . "\n";
	}
}
