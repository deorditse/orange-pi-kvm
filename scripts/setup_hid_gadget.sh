#!/usr/bin/env bash
set -euo pipefail

GADGET=/sys/kernel/config/usb_gadget/opikvm

modprobe libcomposite
mountpoint -q /sys/kernel/config || mount -t configfs configfs /sys/kernel/config

if [[ -e "$GADGET/UDC" ]]; then
  current_udc=$(<"$GADGET/UDC")
  if [[ -n "$current_udc" ]]; then
    printf '' > "$GADGET/UDC"
  fi
fi

mkdir -p "$GADGET"
printf '0x1d6b' > "$GADGET/idVendor"
printf '0x0104' > "$GADGET/idProduct"
printf '0x0100' > "$GADGET/bcdDevice"
printf '0x0200' > "$GADGET/bcdUSB"

mkdir -p "$GADGET/strings/0x409"
serial=$(tr -d '\0' </proc/device-tree/serial-number 2>/dev/null || hostname)
printf '%s' "${serial:-orangepi-zero2w}" > "$GADGET/strings/0x409/serialnumber"
printf 'Orange Pi KVM' > "$GADGET/strings/0x409/manufacturer"
printf 'Remote Keyboard and Mouse' > "$GADGET/strings/0x409/product"

mkdir -p "$GADGET/configs/c.1/strings/0x409"
printf 'HID keyboard and mouse' > "$GADGET/configs/c.1/strings/0x409/configuration"
printf '250' > "$GADGET/configs/c.1/MaxPower"

mkdir -p "$GADGET/functions/hid.keyboard"
printf '1' > "$GADGET/functions/hid.keyboard/protocol"
printf '1' > "$GADGET/functions/hid.keyboard/subclass"
printf '8' > "$GADGET/functions/hid.keyboard/report_length"
printf '\x05\x01\x09\x06\xa1\x01\x05\x07\x19\xe0\x29\xe7\x15\x00\x25\x01\x75\x01\x95\x08\x81\x02\x95\x01\x75\x08\x81\x01\x95\x06\x75\x08\x15\x00\x25\x65\x05\x07\x19\x00\x29\x65\x81\x00\xc0' > "$GADGET/functions/hid.keyboard/report_desc"

mkdir -p "$GADGET/functions/hid.mouse"
printf '2' > "$GADGET/functions/hid.mouse/protocol"
printf '1' > "$GADGET/functions/hid.mouse/subclass"
printf '4' > "$GADGET/functions/hid.mouse/report_length"
printf '\x05\x01\x09\x02\xa1\x01\x09\x01\xa1\x00\x05\x09\x19\x01\x29\x08\x15\x00\x25\x01\x95\x08\x75\x01\x81\x02\x05\x01\x09\x30\x09\x31\x09\x38\x15\x81\x25\x7f\x75\x08\x95\x03\x81\x06\xc0\xc0' > "$GADGET/functions/hid.mouse/report_desc"

ln -sfn "$GADGET/functions/hid.keyboard" "$GADGET/configs/c.1/hid.keyboard"
ln -sfn "$GADGET/functions/hid.mouse" "$GADGET/configs/c.1/hid.mouse"

udc=$(find /sys/class/udc -mindepth 1 -maxdepth 1 -printf '%f\n' | head -n1)
if [[ -z "$udc" ]]; then
  echo 'No USB Device Controller found. Ensure USB0 is in Device mode and the kernel supports USB gadget.' >&2
  exit 1
fi
printf '%s' "$udc" > "$GADGET/UDC"

for _ in {1..50}; do
  if [[ -e /dev/hidg0 && -e /dev/hidg1 ]]; then
    chgrp opikvm /dev/hidg0 /dev/hidg1
    chmod 0660 /dev/hidg0 /dev/hidg1
    exit 0
  fi
  sleep 0.1
done

echo 'HID gadget bound, but /dev/hidg0 and /dev/hidg1 did not appear.' >&2
exit 1
