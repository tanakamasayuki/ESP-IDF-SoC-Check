<?php

require __DIR__ . '/chips_lib.php';

// variant が空の行はチップ全体、variant がある行はパッケージ品種 (品種で増える機能だけ y)
echo "chip\tvariant\tpkg_id\tcores\tgpio_count\twifi\tbt\tble\tieee802154\temb_flash\temb_psram\tnote\n";
foreach(collect_chips() as $chip => $info){
	echo $chip . "\t\t\t" . $info['cores'] . "\t" . $info['gpio_count'] . "\t" . implode("\t", $info['features']) . "\t\n";
	foreach($info['variants'] as $v){
		echo $chip . "\t" . $v['name'] . "\t" . $v['id'] . "\t\t\t" . implode("\t", $v['features']) . "\t" . $v['note'] . "\n";
	}
}
