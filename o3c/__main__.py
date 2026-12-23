"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from . import __version__, config, hid, media, service


def main() -> int:
    ap = argparse.ArgumentParser(prog="o3c-studio", description="Configure a SayoDevice O3C.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--demo", action="store_true", help="open the window with a pretend keypad")
    sub = ap.add_subparsers(dest="cmd")
    show = sub.add_parser("show", help="show a picture, GIF or video on the keypad")
    show.add_argument("what", help="a file, or one of: " + ", ".join(media.BUILT_IN))
    sub.add_parser("stop", help="go back to the keypad's own screen")
    sub.add_parser("info", help="print what the keypad reports about itself")
    dump = sub.add_parser("dump-assets", help="copy the keypad's picture storage to a file (read only)")
    dump.add_argument("file", type=Path)
    sub.add_parser("service", help="run the background service (systemd does this)")
    args = ap.parse_args()

    if args.cmd is None:
        from .ui.app import run
        return run(demo=args.demo)
    try:
        if args.cmd == "service":
            service.Service().forever()
        elif args.cmd == "show":
            cfg = config.load()
            if args.what in media.BUILT_IN:
                cfg.screen = replace(cfg.screen, source=args.what)
            else:
                cfg.screen = config.Screen(path=str(Path(args.what).absolute()))
            media.Player(cfg.screen).close()  # fail here, not silently in the service
            cfg.screen_on = True
            service.sync(cfg)
        elif args.cmd == "stop":
            cfg = config.load()
            cfg.screen_on = False
            service.sync(cfg)
        else:
            from .device import O3C
            dev = O3C()
            if args.cmd == "info":
                dev.load()
                print(f"{dev.name}\nfirmware 0x{dev.firmware:04x}\n"
                      f"{'fast (8 kHz)' if dev.rid == 0x22 else 'standard'} USB mode")
                for group, records in dev.records.items():
                    print(f"{group}: {len(records) or 'not supported by this firmware'}")
            else:
                args.file.write_bytes(dev.read_assets(
                    lambda done, total: print(f"\r{done * 100 // total}%", end="", file=sys.stderr)))
                print(file=sys.stderr)
    except hid.NoPermission:
        print("No permission to open the keypad. Unplug it and plug it back in.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # noqa: BLE001 - every other failure is reported in one line
        print(f"o3c-studio: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
