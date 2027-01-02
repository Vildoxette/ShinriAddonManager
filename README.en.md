<p align="center"><img src="docs/logo.png" alt="" width="128"></p>

# Shinri Addon Manager

[Français](README.md) · **English** · [Русский](README.ru.md)

Customise **Shinri Trial** (started from Shinri Hub): Garry's Mod Workshop addons, characters, music, voices, pictures, objects. Then
share what you made with the other players.

**[Download the latest version](https://github.com/Vildoxette/ShinriAddonManager/releases/latest)** (Windows 10 and 11, 64-bit)
&nbsp; ![Latest version](https://img.shields.io/github/v/release/Vildoxette/ShinriAddonManager?label=latest%20version&color=d91f36)

This page describes version 1.8.2. The app is available in French, English and Russian.

![Home page](docs/en/home.png)

- **Install** an addon, or a **whole collection**, by pasting a single Steam Workshop link;
- **replace a character**: its 3D model, which you can turn around on screen before applying it, its trial sprites, its interruption
  image, or a single expression. Your picture is given the size and place of the original character;
- **replace a resource**: music, Monokuma's voice, sound effects, textures, pictures, interface, **3D objects** (scenery, weapons,
  vehicles) at the size of the original, including those of Jabberwock Island;
- **share** one item, a whole character or your entire setup, with a **code** to paste in a message, as a file, or in the **Community
  Workshop**;
- **turn each change on or off** with a switch: it stays saved in the app, ready to come back;
- **go back to the original** in one click, item by item, and **change your mind**: what you remove stays in a trash for 30 days;
- **make it yours**: background banner, colours, and the music of the game;
- **update** from within the app, without downloading the installer again.

> ⚠ **Do not use this software to cheat.** Changing the game to gain an advantage over other players, for example with an amplified sound,
> can get you punished in Shinri Trial.

*Made by Vildox. Unofficial community tool, not affiliated with Valve, Facepunch or Spike Chunsoft. It was developed entirely with
Claude, an AI.*

## Installing the app

Download **`ShinriAddonManager-Setup.exe`** from the [releases page](https://github.com/Vildoxette/ShinriAddonManager/releases/latest)
and run it. It creates a shortcut on the desktop, and the app can be uninstalled from Windows. It needs neither administrator rights
nor Python.

The installer is not digitally signed: the first time, Windows may show “Windows protected your PC” → *More info* → *Run anyway*.

Do you already have an older version? Run the installer over it: settings, addons and replacements are kept. Since 1.5.0, updates are
made inside the app.

**You need**: Steam, Garry's Mod installed (it provides `gmad.exe`), and Shinri Trial Host installed. Steam and the game are detected
at the first start; otherwise, set them in **Settings**.

**Language**: the one of Windows (English if Windows is neither in French nor in Russian). To change it, click the globe at the bottom
left, or open **Settings**. Characters have their official name in each language of the game.

**Lost?** Hold the mouse over any button: a tip says what it does. And each page has a **?** button that reminds you how to use it, in
three steps.

| Page | Contents |
|---|---|
| **Home** | Where to start, and what is waiting or in place |
| *Change the game* | |
| **Characters** | 3D model, accessories, trial sprites, interruption image |
| **Sounds, pictures, objects** | Music, voices, sounds, textures, pictures, interface, 3D objects |
| **Workshop addons** | *Install an addon*: one link and it is installed. *My addons*: turn on or off, priority, reinstall, uninstall |
| *Manage and share* | |
| **My changes** | Everything you changed: turn on or off, edit, restore, share |
| **Send and receive** | Share with a code, a file or the Workshop, and open what a friend sent you |
| **Community Workshop** | The packs and collections of the other players, and yours |
| *The app* | |
| **Personalise** | Background picture, colours, music |
| **Settings** | Language, text size, updates of the app and of the packs, folders, background removal, log, reporting a problem |

## Installing an addon or a collection

1. Subscribe on the Workshop and let Steam finish the download.
2. Paste the link (or the ID) in **Install an addon**. For several: one per line. Or click **Already downloaded…**: every addon Steam
   has on your PC, with a picture and what it contains, without looking for a link.
3. Click **Install into Shinri Trial**. If the addon needs others, they are installed with it.
4. Start the game from Shinri Hub. If it was already open, restart it.

The link of a **collection** shows its addons, all ticked: untick the ones you do not want. An addon that fails does not stop the
next ones. The official files of the game (“Sprites 1 @ ST”…) are set apart and never copied again, and a collection never applies a
character replacement by itself.

If an addon is not on the disk, the app **does not pretend to download it**: it opens its Workshop page.

> ⚠ Third-party addons may be incompatible with Shinri Trial. “Installation finished” means that the files were copied correctly,
> **not** that the addon works in the game: the app does not check that.

## Replacing a character

The principle is the same everywhere: **choosing a file prepares the replacement** (“Change waiting”), **Apply the changes** puts it
in the game (“Active”), and **Restore the original** takes it out. Restart the game to see the result.

**3D model.** Paste the link of a playermodel and click **Analyse**, or pick it in **Already downloaded…**. The character is shown in
3D: drag to turn it, use the wheel to move closer, and compare **New** with what is **In game**. The summary tells exactly what is
going to change, which textures or addons are missing, and which other addons touch the same character.

**Accessories.** If the model wears a separate hat, bag or cape, **Accessories…** lets you choose what it wears, watching it change on
screen, and what can be taken off in the game's inventory. The game only sends a limited number of settings per character, often a
single one: in that case, several accessories come off together. Is an accessory there from the start, tears for example? Set it to
**Nothing (removed)** and untick **Changeable in the inventory**. A model placed before version 1.7.0 can be fixed from **My changes**
→ **Fix the accessories**.

**Emotes.** In the game, emotes (joy, anger, sadness, closed eyes…) call the movements of the face by their name, and a Workshop model
gives them other names: its face stayed still. The app now links these names to the closest expressions of the new model. If it has no
expressions at all, the summary says so. A model placed before version 1.8.0 has a **Make the emotes work** button, on the character's
page and in **My changes**.

**A red “ERROR” instead of the character?** Version 1.7.0 did not prepare properly the models that have both accessories and facial
expressions, and the game refused them. Update the app: it repairs them by itself when it starts.

**Trial sprites.** Each picture of the character has its card: the original on the left, its replacement on the right, at the same
scale. Choose a picture from your PC, drop several at once, or take a pack from the Workshop with **Import a pack**.

- **Size and place.** The empty space around the character is ignored: the app finds the face, the eyes and the shoulders, and places
  your character like the original. A big hat or a cape does not make it shrink. For a mascot, or a character without a human face, it
  compares the whole outlines. If your character is wider than the game's frame, the frame is widened rather than cutting off an arm or a
  cape. The preview shows exactly the picture the game will display.
- **Sprites that are too big or cut off**, placed with an older version? **Reframe everything automatically** gives all the expressions
  the size and place of the original at once. The app asks before touching the ones you adjusted yourself, and **Back to the previous
  framing** undoes it all.
- **Adjusting.** If the placement does not suit you, open the framing: compare with the original side by side or superimposed, move the
  character with the mouse or pixel by pixel with the arrow keys, change the **Size of the character in the game** (from 2 to 1000%). The
  **Preview zoom** only changes what you see. **Back to automatic placement** cancels your settings, and **Apply this setting to the
  selected expressions** copies them.
- **Retouching the original.** **Save the original** copies the game's picture to your PC, as a PNG, at its real size and with its
  transparency; **Save all the originals…** does the same for the whole outfit. If you only change its colours, the picture you put back
  keeps exactly the same place and size.
- **Interruption image.** This is the slanted picture that crosses the screen when the character interrupts a debate. Some characters
  have several per outfit, and the game shows one each time: choosing one replaces them all, and the page points out the ones that are
  still original.

**Background of the pictures.** The background of a picture from your PC is removed before it is placed, for sprites as well as for
interruptions. The preview can be seen on a light, dark or checkered background; a brush **erases** or **restores** an area. **Keep the
scenery** goes back to the starting picture, and importing several at once lets you choose which ones keep their scenery. Your file is
never modified. For difficult pictures, a more precise cut-out can be downloaded in *Settings* (optional).

In the game, expressions are numbered: they have no name.

## Replacing a resource

The **Sounds, pictures, objects** page lists what Shinri Trial really loads on your PC, sorted by category, with a search box.

![Replacing one of Monokuma's lines](docs/en/sounds.png)

- **Pictures**: the original and the replacement side by side, at the size the game expects.
- **Sounds**: listen to the original and to the replacement at the same point. MP3, OGG, WAV and FLAC are accepted, converted to the
  expected format, and set to the same volume if you wish. A sound that loops in the game also loops once replaced.
- **No cheating**: you can put in something very different, unless it gives an advantage over the other players. The app compares your file
  with the game's:
  - a **sound** heard during the game (weapon, footstep, door, fire…) keeps the length and volume of the original, and cannot be silent;
  - a **picture** used during the game (smoke, picture that covers the screen, torch, footprint…) cannot be empty, have holes or stand out more;
  - a **3D object** keeps roughly the size of the original, and hides at least half of what it hid; a door, all of it;
  - 3D traps and keys, materials and particles cannot be replaced.

  A pack or a Workshop addon follows the same rule: its sounds are adjusted, and what would help to cheat is not installed. Music, Monokuma's
  voices, dances, trials, menus, icons and blood stay free.
- **Save the original** copies a picture or a sound of the game to your PC, and **Save these originals…** all those of the list.
- **Cut and set the volume**: keep one or several parts of your file, in the order you like, with fades; compare the volume with the
  original's, by ear and in figures. Your file is never modified, and you can come back to the cut later.
- **3D objects**: furniture, weapons, held items, vehicles. Choose the model that takes the place in a Workshop addon or in a folder:
  the app draws the original and the new one side by side. Only the appearance changes, and only for you: the object keeps its place and
  its collisions. If it is much bigger or smaller than the original, it is brought back **to its size**, standing, hanging or leaning in
  the same place; a percentage lets you make it bigger or smaller to your taste, even later on. The app warns you if textures are
  missing, or if the object is not made to be held in the hand.
- **Other versions**: if a resource also exists in high definition or in another language, the app offers to replace them together.
- **Import an addon or a folder**: everything that matches a resource of the game is offered at once.
- **Advanced mode**: to aim at a precise file that is not in the list, by its path.

![Replacing a 3D object](docs/en/objects.png)

**When the game is updated**, the list follows: when it starts, the app reads the list of Shinri Trial's official packages on Steam
again, and what a new map brings shows up without waiting for a new version of the app. A novelty first bears the name of its file.
Dances keep their original title in every language.

## Turning on, turning off, keeping for later

In **My changes**, on the page of a character or resource, and in **My addons**, each item has its switch. Turning it off takes it out
of the game and stores it in the app, with no file to manage and nothing to publish; turning it on puts it back as it was. When a new
replacement takes the place of another, the old one is kept the same way: you go from one to the other in one click. **Turn all off**
gives the original game back.

**Restore the original** and **Delete** move the change to the **trash**, where it stays for 30 days: **Go back** undoes your last
click, and **Trash**, in **My changes**, gives back what was removed earlier.

**When the author of an addon improves its model, sprites or sounds**, the home page and **My changes** tell you. **Update** takes the
new version with your settings (accessories, framing, cut, volume, size), and **Keep mine** stops mentioning it until the next one.
Nothing changes without your click, and the old version stays in the trash.

## Sharing and installing packs

Each character and each resource has its **Share** button, on its page once the replacement is applied, and in **My changes**. There, as
in **Send and receive**, the button at the top shares everything you tick: models, sprites, music and pictures together. A pack can be
shared in three ways:

- **a code**: a text to paste in Discord or elsewhere, without sending or hosting anything. Your friend opens **Send and receive** and
  clicks **I have a code**. A code only contains references to Steam addons: it cannot carry the pictures, sounds or objects of your
  PC;
- **a file** `.shinripack` to send to a friend, with your pictures and sounds;
- **the Community Workshop**.

**A collection** gathers several packs, including the ones you already saved, in a single file or a single code.

- Your pictures and sounds travel in the pack, with their framing. Large pictures are made lighter in it, with no visible difference;
  yours, on your PC, do not change. The files of Steam addons are not copied: the pack remembers their link, and your friend
  subscribes to them. A 3D model or object that comes from a folder of your PC cannot be shared.
- **To open it**: double-click it, drop it on the app, or **Send and receive** → **Open a file I received**. You see what it contains,
  which addons are missing and which of your settings it would replace, and you choose what you apply. Each picture is shown large,
  before and after; you can listen to the sounds and turn the characters around in 3D. Nothing is installed yet.
- **Removing it** gives you back the setup from before, even if you installed others since.

### Community Workshop

- **Search** by word, character or category, open a page, **Install**. No account to create. **See everything before installing**
  downloads the pack and shows in detail what it changes.
- **When an author updates a pack** you installed, the app tells you when it opens: **Update everything** does it in one click,
  **Automatically** will do it without asking from then on. What you changed, turned off or removed yourself stays as it is.
- **A collection** gathers several packs, yours and those of others: **Install everything** does it all at once, and each one can be
  removed separately or all together.
- **Publish** a single item, a complete pack, or a collection in which each character and each category has its own page. An update
  keeps the same page. You can remove it whenever you like.
- **Report** content from its page.
- **My author key**: it proves that your publications are yours. Copy it somewhere, you will need it if you change PC.

Only share pictures and sounds you are allowed to share. To open or manage the server: [serveur/README.md](serveur/README.md) (in
French).

## When an addon needs another one

On Steam, subscribing to an addon also offers to subscribe to its **“Required items”**. Example: “Pink blood for Shinri Trial” needs
“Pink Blood”; with only one of them, the result in the game is incomplete. The app reads this list on the Steam page of the addon,
installs what is already downloaded, offers the page of what is missing, and reminds you in **My addons**. The base content of Shinri
Trial, often declared as required, is never copied again. This can be turned off in *Settings*.

## When two addons change the same thing

Some addons ask to be put “at the very bottom of the load order” in Garry's Mod. Shinri Hub does not use this list: the names of the
folders decide. In **My addons**, the app points out an addon **hidden** by another, and **Give priority** moves it before all the
others. Close the game before changing a priority.

## Personalising the app

- **Background picture**: the Shinri Trial menu, any banner of the game, a picture of yours, or none. It is shown large on the home
  page and discreetly behind the pages (adjustable). **Frame the picture…** moves it and changes its size, with a preview;
- **colours**: eight ready-made sets, or your own. The shades are adjusted so that everything stays readable;
- **music**: a soundtrack of the game on repeat, “Wonderful Dead 001” at first. Choose another one, leave it to chance, set the volume
  or turn it off, at the bottom left. It goes quiet when you listen to a sound.

These pictures and tracks are read from the game installed on your PC: the app contains none of them.

## Updates of the app

When it opens, the app asks GitHub whether there is a newer version. It shows its number and what is new; **Update and restart** does
the rest. The file is checked before being installed, and the current version is kept if anything fails. Settings, addons, replacements,
packs and backups are left alone. These offers can be turned off in *Settings*.

**An update can be mandatory**, for example to fix a serious defect. The app then only shows the update screen, and remembers it without
Internet; what is in place in the game stays there. It also locks after 7 days without being able to reach GitHub, and warns you two days
before. If the download fails, it gives the direct link to the installer.

## Privacy and signature

The app sends nothing about you: no account, no advertising, no statistics. It reads public pages of GitHub and Steam, like a browser, and
the Community Workshop when you use it. If you installed one of its packs, it also asks it, when the app opens, whether there is a new
version (can be turned off). The details, and how the installer is built, are in the
[Code signing policy](docs/CODE_SIGNING.md).

## Troubleshooting

- **A replacement does not show in the game**: restart the game. **My changes** points out a damaged replacement, or one made useless by
  an update of the game. A pink and black checkerboard = missing texture: the summary says which one.
- **The old interruption image comes back**: the character's page says whether an original one is left. Check the outfit too: each one
  has its own pictures.
- **“Addon not found”**: Steam has not downloaded it (yet). Subscribe, wait until it is done, try again.
- **“Access denied” / “used by another program”**: close Shinri Trial, then try again. If Steam is installed in a folder protected by
  Windows, run the app as administrator (the only case where it helps).
- **An update fails**: the current version still works. Try again later, or run the new installer over it.
- **Something else**: *Settings* → **Report a problem**. The app prepares a message with everything needed to help you: just paste it on
  Discord, or in an [issue](https://github.com/Vildoxette/ShinriAddonManager/issues). Nothing is sent by itself, and the name of your
  Windows account is not in it.

## What was checked, and what was not

**In the game, on a real PC**: the trial sprites replaced with version 1.4.0 are shown; a 3D model with accessories is shown, and its hat
and cape can be taken off in the inventory (version 1.7.1).

**Still to be confirmed in the game**: the size and place of the sprites of version 1.8.2 during a trial, above all those whose frame was
widened, the interruption image, the emotes on a replaced model, and whether the replaced music, sounds (including loops),
pictures and 3D objects are used. The placement was written from the game's scripts (panel of fixed height, transparency
threshold), and the files aimed at are the ones these scripts load.

**Checked in the app**: installation, replacements, packs, collections and updates, with the `.exe` files in a simulated Windows
environment (Wine), on real addons and real sprites. A pack opened on a second simulated PC gives the same result. A disk failure caused
at each step always gave the previous state back. Version 1.8.2 was tried on a real Windows 11 PC. The details are in
[docs/TECHNIQUE.md](docs/TECHNIQUE.md) (in French).

The app cannot check that an addon is compatible with Shinri Trial: for your first try, install one you know.

## Going further

These documents are in French:

- [docs/TECHNIQUE.md](docs/TECHNIQUE.md): how it works, security, code, building;
- [PUBLIER.md](PUBLIER.md): trying and publishing a new version;
- [serveur/README.md](serveur/README.md): opening and managing the Community Workshop.

A sentence badly translated? [Tell us](https://github.com/Vildoxette/ShinriAddonManager/issues): the translations are in
`assets/langues/en.json` and `ru.json`.

## Licence

[MIT](LICENSE): you may use, modify and share this code, provided you keep the author's notice. The included libraries, font and icons
keep their own licences, listed in [assets/licences.txt](assets/licences.txt).

The app contains no model, sprite, sound or script of Shinri Trial, Garry's Mod or the Workshop: the picture on the home page is read
from your game. It only includes the list of the characters (names and locations of their files), in case the game has not been started
yet.
