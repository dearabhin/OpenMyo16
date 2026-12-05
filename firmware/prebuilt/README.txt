Built from this tree with ESP-IDF v5.3.2 for the XIAO ESP32-S3 (8 MB flash).
The embedded model is the PLACEHOLDER trained on synthetic data: acquisition, USB streaming,
SD logging, self-tests and BLE HID pairing work, gesture output is meaningless until you retrain.

  python -m esptool --chip esp32s3 -b 460800 write_flash --flash_mode dio --flash_size 8MB --flash_freq 80m \
      0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 openmyo16.bin
