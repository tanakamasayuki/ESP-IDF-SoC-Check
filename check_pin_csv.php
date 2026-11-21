<?php

require __DIR__ . '/pins_lib.php';

$columns = array('analog', 'rtc', 'comment', 'uart0', 'usb', 'strapping', 'strapping_default', 'strapping_confidence', 'strapping_verified');

echo "chip\tgpio\tusage\tanalog\trtc_lp_gpio\tcomment\tuart0\tusb\tstrapping\tstrapping_default\tstrapping_confidence\tstrapping_verified\n";
foreach(collect_pins() as $chip => $info){
	foreach($info['pins'] as $gpio => $item){
		echo $chip . "\t" . $gpio . "\t" . implode(" ", $item['usage']);
		foreach($columns as $c){
			echo "\t" . $item[$c];
		}
		echo "\n";
	}
}
