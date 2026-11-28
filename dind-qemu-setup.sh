#!/bin/sh
# Register qemu-arm (armv7) binfmt handler inside the esphome-dind container's
# init mount namespace. Re-run after every `docker rm`/recreate of esphome-dind.
set -e

QEMU_BIN=/usr/bin/qemu-arm-static

if [ ! -f qemu-arm-static ]; then
    docker create --name bfmt-extract tonistiigi/binfmt --install arm >/dev/null
    docker cp bfmt-extract:/usr/bin/qemu-arm ./qemu-arm-static
    docker rm bfmt-extract >/dev/null
fi

docker cp qemu-arm-static esphome-dind:$QEMU_BIN
docker exec esphome-dind sh -c "
    chmod 755 $QEMU_BIN
    mkdir -p /proc/sys/fs/binfmt_misc
    mountpoint -q /proc/sys/fs/binfmt_misc || mount -t binfmt_misc binfmt_misc /proc/sys/fs/binfmt_misc
    [ -f /proc/sys/fs/binfmt_misc/qemu-arm ] && echo -1 > /proc/sys/fs/binfmt_misc/qemu-arm
    # Match ELF32 LE with e_machine=EM_ARM(0x28); mask off e_ident[7] (OS ABI)
    # and the low bit of e_machine so both ET_EXEC and ET_DYN (PIE) match.
    echo -e ':qemu-arm:M:0:\x7fELF\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x28\x00:\xff\xff\xff\xff\xff\xff\xff\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\xfe\xff:$QEMU_BIN:PCF' > /proc/sys/fs/binfmt_misc/register
    grep -E 'enabled|interpreter' /proc/sys/fs/binfmt_misc/qemu-arm
"

docker exec esphome-dind docker run --rm --network=host --platform linux/arm/v7 alpine uname -m
