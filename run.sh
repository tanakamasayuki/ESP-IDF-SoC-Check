rm -rfv esp-idf-master esptool-master
rm -rfv master.zip

wget https://github.com/espressif/esp-idf/archive/refs/heads/master.zip
unzip master.zip
rm -rfv master.zip

# 型番の判定ロジック (チップ品種表用)
wget https://github.com/espressif/esptool/archive/refs/heads/master.zip
unzip master.zip
rm -rfv master.zip

php check_soc_csv.php >soc.csv
php check_soc_html.php >soc.html
php check_pin_csv.php >pins.csv
php check_pin_html.php >pins.html
# chip_variants.csv / chip_features.csv / chip_efuse_fields.csv を書き出す (chips.csv, chips.html が読む)
python3 check_chip_variant_csv.py
php check_chip_csv.php >chips.csv
php check_chip_html.php >chips.html

rm -rfv esp-idf-master esptool-master
