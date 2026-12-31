# OnePlus 11 (salami / PHB110) Native OS Build

Automated GitHub Actions build of native (UniXNU / UEFI) images for OnePlus 11 16 GB:

- **macOS 27.3 (`26C5035r`)**: built on UniXNU `114d5fa7` with NativeMetal, merged with OnePlus 11 `salami` board glue (Mu-Silicium `salamiPkg` UEFI, `unixnu`-only `ShengUfs`, Synaptics S3908 touch, AMB670YF07 backlight, ADSP battery, WCN7850 Wi-Fi).
- **iOS 27.0.1 (`24A446`) fallback**: upstream `justinthebergejr/UniXNU-salami` verified stack on pin `00f47f6`.

## Safety

- No proprietary firmware blobs, ZAP shaders or personal data are committed to this repository.
- `a740_zap.mbn` and `tfa98xx.cnt` are passed only via encrypted GitHub Actions Secrets.
- Images are written only to a dedicated GPT partition named `unixnu` (`sda15`), never to Android `userdata` (`sda14`).
- Booting uses `fastboot boot <uefi-boot.img>` from RAM; a normal reboot returns to Android.
