# ESP32 SoC table

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/soc.html

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/soc.csv

# ESP32 GPIO pin table

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/pins.html

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/pins.csv

Strapping pins are maintained manually in `strapping.csv` (from datasheets).

The GPIO table includes [ESP32 PSRAM module notes](https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/pins.html#esp32-psram),
including ESP32-WROOM-32E/32UE N4R2, N8R2, and N16R2 variants with 2 MB in-package PSRAM.
On these variants, GPIO16 is reserved for PSRAM while GPIO17 remains available.
See the [module datasheet](https://documentation.espressif.com/esp32-wroom-32e_esp32-wroom-32ue_datasheet_en.pdf),
Tables 1/2 and Table 3 note 3. Module variants share the `esp32` strapping rows.

# ESP32 chip table

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/chips.html

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/chips.csv

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/chip_variants.csv

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/chip_features.csv

https://tanakamasayuki.github.io/ESP-IDF-SoC-Check/chip_efuse_fields.csv

Variant names (e.g. ESP32-S0WD, ESP32-PICO-V3) are enumerated from esptool's chip detection logic. The eFuse bit positions needed to detect a variant yourself are listed alongside.
