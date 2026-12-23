# O3C Studio

Customise the **SayoDevice O3C** keypad on Arch Linux. It is a native Wayland app made for Hyprland, and it works on any other desktop too.

![O3C Studio](docs/screenshot.png)

## Install

```sh
curl -fLo /tmp/o3c-studio.pkg.tar.zst https://github.com/ppcharcoal/o3c/releases/latest/download/o3c-studio.pkg.tar.zst && sudo pacman -U /tmp/o3c-studio.pkg.tar.zst
```

Then open **O3C Studio** from your launcher, or run `o3c-studio`. If pacman cannot download a dependency, update first with `sudo pacman -Syu`. Run the same command again to update the app, and `sudo pacman -Rs o3c-studio` to remove it.

## What it does

- **Screen**: drop in a picture, GIF or video, or use the built-in clock, rainbow or stars. Zoom, drag, rotate and add a caption, then press *Show on keypad*. It comes back every time you log in.
- **Idle and active screens**: pick one picture for when you are not typing and others for while a key is held, with a separate one for each key if you like.
- **Workshop**: nine mods, including six Bongo Cats that hit the key you press. One click installs them.
- **Keypad's own screens**: edit what the keypad draws by itself while in use and while asleep, or switch to its built-in Bongo Cat.
- **Keys and knob**: shortcuts, media keys, mouse actions, or *Run a command*.
- **Lights**: one effect for the whole keypad, or a colour and effect for each key.
- **Feel**: actuation point, release point and rapid trigger, with a live view of key travel.
- **Backups**: the first connection makes one by itself.

Changes to keys, lights, feel and the keypad's own screen are active at once. *Save to keypad* makes them permanent, *Undo* drops them.

## Good to know

- **Not yet tested on a real keypad by its author.** The data formats come from USB captures of firmware `0x090c` and from other open projects, and the tests replay those captures. Please [open an issue](https://github.com/ppcharcoal/o3c/issues) if something is off.
- Pictures and animations are **played from your computer**, not stored in the keypad. On a computer without this app, the keypad shows its own screen.
- The app never sends firmware, bootloader, factory reset, lock or calibration commands. They are blocked in the code.
- Animations are smooth in the keypad's 8000 Hz mode and slow in the others.
- If the keypad is not found right after installing, unplug it and plug it back in.

## Workshop

The list is [`o3c/workshop.json`](o3c/workshop.json) in this repository, and the app always reads the newest one. Files come from their authors' own repositories, are checked against a fixed checksum, and can only contain pictures. [Share your own](docs/WORKSHOP.md).

Thanks to the authors of the current mods, all under the MIT license: [QueenDekim](https://github.com/QueenDekim/bongocat), [HamishDuncanson and kuroni](https://github.com/kuroni/bongocat-osu), [luinbytes](https://github.com/luinbytes/bongocat) and [hrusyd](https://github.com/hrusyd/animated-pixel-art-studio). Bongo Cat was created by StrayRogue.

## Hyprland

Nothing needs to be added to your config. *Run a command* keys are handled by a small user service (`o3c-screen.service`), so they work with both the old and the Lua config. To float the window on Hyprland 0.55 or newer:

```lua
hl.window_rule({ match = { class = "o3c-studio" }, float = true })
```

## Command line

```sh
o3c-studio show cat.gif     # or: clock, rainbow, stars
o3c-studio stop
o3c-studio info
o3c-studio --demo           # try the window without a keypad
```

## Development

```sh
python -m pytest            # needs python-pytest and the packages in packaging/PKGBUILD
python -m o3c --demo
cd packaging && makepkg -si
```

The USB protocol is described in [docs/PROTOCOL.md](docs/PROTOCOL.md). MIT license. This project is not affiliated with SayoDevice.
