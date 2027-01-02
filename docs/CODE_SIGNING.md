# Code signing policy

**Status: not signed yet.** Shinri Addon Manager is preparing its application to SignPath Foundation, which signs open source software
free of charge. Until it is accepted, Windows shows a warning the first time the installer is started, and this page describes the rules
the project already follows.

Once the application is accepted: *free code signing provided by [SignPath.io](https://about.signpath.io), certificate by
[SignPath Foundation](https://signpath.org)*. Windows will then show “SignPath Foundation” as the publisher.

## Who does what

| Role | Who |
|---|---|
| Authors (committers) and reviewers | [Vildoxette](https://github.com/Vildoxette) (Vildox) |
| Approvers | [Vildoxette](https://github.com/Vildoxette) (Vildox) |

Every change proposed by someone else is reviewed before being merged. Every release is approved by hand before being signed. The accounts
that can change the code or approve a signature use two-factor authentication.

## What is signed, and how it is built

- Only `ShinriAddonManager-Setup.exe`, built from the code of this repository under the [MIT licence](../LICENSE).
- It is built on a computer of GitHub by [installateur.yml](../.github/workflows/installateur.yml): tests, program (PyInstaller), then
  installer (NSIS). Anyone can read each step and its log in the *Actions* tab.
- The included libraries are open source and keep their own signatures, if they have one. They are listed with their licences in
  [assets/licences.txt](../assets/licences.txt).
- The product name is always “Shinri Addon Manager”, and the product version is the one shown in the app.

## Privacy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person
installing or operating it, with one exception that can be turned off: when packs of the Community Workshop are installed, their numbers
are sent to it when the app opens, to know whether they have a new version. It has no account, no advertising, no statistics and no crash
report sent by itself.

It reads public pages, like a web browser would. The sites below therefore see the IP address of the PC, and nothing else about you:

| Site | When | Can be turned off |
|---|---|---|
| GitHub | Is there a newer version? When the app opens (at most once an hour), then every 6 hours while it stays open. Where is the Community Workshop? When the app opens if you installed one of its packs, or when you open a page that uses it | No: a version can be mandatory. *Settings* only turns off the offers of the other ones |
| Steam | Title and required items of your addons, list of the official packages of Shinri Trial | Required items, in *Settings* |
| Community Workshop | When you open it, or a page that offers to publish in it (**My changes**, **Send and receive**). When the app opens, only if you installed packs from it: is there a new version of them? Only their numbers are sent | The check when the app opens, in *Settings* |

Without an answer from GitHub for 7 days, the app stops working until it can check again. Nothing else is sent, and nothing changes in the
game.

**What you publish in the Community Workshop** is what you chose to send: the pack, its title, its description and the name you typed. A
secret key made on your PC proves that a publication is yours; the server only keeps its fingerprint. IP addresses are not stored: a
fingerprint is used to count each installation and each report once.

**“Report a problem”** prepares a text that you copy yourself. Nothing is sent, and the name of your Windows account is removed from it.

Privacy policies of these services: [GitHub](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement),
[Steam](https://store.steampowered.com/privacy_agreement/), [Cloudflare](https://www.cloudflare.com/privacypolicy/) (which hosts the
Community Workshop).

## What it changes on your PC

It is installed for your Windows account only, without administrator rights. It writes in its own folder, in its data folder
(`%LOCALAPPDATA%\ShinriAddonManager`) and in the `addons` folder of Shinri Trial, never in the files of the game or of the Steam
Workshop. The Windows settings are not changed, apart from the shortcuts and the `.shinripack` file type.

To uninstall it: Windows *Settings* → *Apps* → *Shinri Addon Manager* → *Uninstall*. It asks whether to erase your settings as well. To get
the original game back first, open **My changes** → **Turn all off**.

## Reporting a problem with a signature

A signed file that looks suspicious, or that does not come from the [releases page](https://github.com/Vildoxette/ShinriAddonManager/releases)?
Tell us in an [issue](https://github.com/Vildoxette/ShinriAddonManager/issues).
