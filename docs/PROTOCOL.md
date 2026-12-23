# O3C USB protocol, as used here

USB `8089:0009`. On Linux the config channel is the hidraw node whose report descriptor has vendor page `0xFF12` (report `0x22`, 1024 bytes, 8000 Hz mode) or `0xFF11` (report `0x21`, 64 bytes, other polling rates). Integers are little-endian.

| Byte | Meaning |
|---|---|
| 0 | Report ID |
| 1 | Echo, returned in the reply. 0 marks unsolicited status reports |
| 2-3 | Sum of all 16-bit words of the report except this one |
| 4-5 | Low 10 bits: payload size + 4. High 6 bits: status |
| 6 | Command |
| 7 | Index |
| 8- | Payload |

Status: 0 done, 1 more follows, 2/3 text (GB18030 / UTF-16), `0x10` no such index, `0x11` past the end, `0x3F` unknown command. A command without a payload reads a record; with one it writes it to RAM. `0x0D` with `96 72` saves to flash.

| Command | Content | Source |
|---|---|---|
| `0x00` | Model, firmware, list of supported commands from byte 12 | captured |
| `0x10` | Key 0-5 (3 keys, knob press, left, right). From byte 16, 8 bytes per Fn layer: mode, 3 options, 4 values | captured |
| `0x11` | LED 0-2. From byte 16: mode/source/speed, event, on, off, R, G, B, table | captured, vendor tables |
| `0x15` | Index 1: travel of the three keys in µm | documented by Kaekey |
| `0x1C` | Analog settings; bytes 0-7 and 10-11 are readings and calibration | documented by Kaekey |
| `0x1E` | Pressed inputs, one bit each, active low | sayodevice-o3c-fuckerr |
| `0x20` | Picture storage, addressed. Only read here | sayo_api_rs |
| `0x22` | Main screen layer 0-15 | captured |
| `0x23` | Sleep screen layer 0-15, same records | khang06, sayo_api_rs |
| `0x25` | Framebuffer: u32 byte offset, then RGB565 pixels of 160x80 | Sayo_Streaming |
| `0x26` | Whole-pad light effect: R, G, B, on, mode, style, speed, brightness | captured |
| `0x3E` | Sent before each streamed frame with `00 00 00 00 01` | Sayo_Streaming |

Key modes: 0 modifiers + key, 1 modifiers + three keys, 2 mouse (buttons, x, y, wheel), 3 media.

## Thanks

- [storagebits/sayo-rea](https://github.com/storagebits/sayo-rea) (MIT): the captures used as test data
- [Kaekey](https://github.com/Kaekey/Kaekey): analog settings, checked on hardware
- [binik17/Sayo_Streaming](https://github.com/binik17/Sayo_Streaming): screen streaming
- [Sayobot/SayoDevice_manual](https://github.com/Sayobot/SayoDevice_manual) (MIT): key, media and light mode tables
- [svr2kos2/sayo_api_rs](https://github.com/svr2kos2/sayo_api_rs), [LiTLiTschi/sayodevice-o3c-fuckerr](https://github.com/LiTLiTschi/sayodevice-o3c-fuckerr) and [khang06's notes](https://gist.github.com/khang06/6186543b560548370ce7cc08cad7f710): record layouts

## Not done: storing pictures in the keypad

Pictures live in command `0x20` as a 12-byte header (type, frame, count, width, height, size) plus data, written in 4096-byte steps. The meaning of the type values and the compression is not confirmed, and a wrong write could overwrite the built-in pictures, so this app only reads it. `o3c-studio dump-assets file.bin` makes a copy for anyone who wants to work it out.
