<p align="center"><img src="docs/icon.png" width="96" alt=""></p>
<h1 align="center">Artpile</h1>
<p align="center">An unofficial Windows downloader and library for images and videos from Civitai.</p>
<p align="center"><a href="../../releases/latest"><b>Download the latest version</b></a></p>

![Everything downloaded from one creator in Artpile, with the details of the chosen picture](docs/library.png)

> **Unofficial.** Artpile is not made by, connected to or approved by Civitai.
>
> **18+.** Depending on the ratings you choose, it can download adult content.

## What it does

- **Download** everything from a creator, a model, single versions of a model, or a tag. Separate several with commas, or paste a Civitai link.
- **Choose what you get**: images, videos or both, original or smaller files, content rating, period, base model and tags to exclude.
- **Get only what's new.** Artpile remembers what you have, and "Get new" fetches newer posts from the creators in your library.
- **Browse your library** by creator, model, version and tag, search by words from the prompt, and give files a heart.
- **See how it was made**: prompt, settings, tags, models and LoRAs, also saved as a text file next to each picture if you want.
- **Find duplicates** and send the extra copies to the Recycle Bin.

It runs from its own folder: no installer, no account, no ads and no tracking.

## Getting started

You need 64-bit Windows 10 or 11.

1. Download `Artpile-1.0.0-windows.zip` from the [latest release](../../releases/latest).
2. Right-click it, choose **Extract All**, and pick a folder where you can save files, such as your Documents. Don't start Artpile from inside the zip.
3. Open `Artpile.exe`.
4. Choose **Creator**, **Model** or **Tag**, type a name or paste a link, and press **Start**.

**Windows may warn you** that it doesn't know the program, because Artpile isn't signed with a paid certificate. Some antivirus programs can do the same. The full source code is here, so you can check it or [build it yourself](#building-it-yourself). Each release also lists the checksum of the zip.

The [manual](docs/manual.txt) explains every option and all keyboard shortcuts.

## Screenshots

| A file's details | More options |
| --- | --- |
| ![A large picture with its tags and the models it was made with](docs/details.png) | ![The save folder, limits, API key and other options](docs/options.png) |

The pictures in these screenshots are by MMINC, the maker of Artpile. They are not covered by Artpile's license.

## Your own Civitai key

You can add your own Civitai API key under **More options**. It's optional. You can make one in your account settings on civitai.com. Artpile saves it encrypted for your Windows user and only sends it to civitai.com. Never share your key, also not in a bug report.

## Privacy

Artpile only talks to Civitai and the servers that hold its files. Your settings, history and log stay in the `data` folder next to the program.

## Please use it with care

- **The files belong to the people who made them.** Being able to download something doesn't make it yours. Don't repost or sell someone's work without their permission.
- Follow [Civitai's terms](https://civitai.com/content/tos) and the laws where you live. How you use Artpile is your own responsibility.
- Artpile waits between its questions to Civitai. Keep **Downloads at once** modest.

## Building it yourself

You need [Python](https://www.python.org/downloads/) 3.11 or newer. Download the source code and run `src\build.bat`. It says where it put the program when it's done.

To run it without building:

```
cd src
pip install -r requirements.txt
python app.py
```

## Problems and ideas

[Open an issue](../../issues). Say what you did, what happened and what you expected. `data\log.txt` often helps, but it can contain names of creators and folders, so look through it before you share it. Please don't post adult pictures.

## Credits and license

Artpile is based on [CivitAI_Image_grabber](https://github.com/Confuzu/CivitAI_Image_grabber) 1.3 by **Confuzu**. Thank you! The download engine was adapted from it in December 2026, and the window, the library and the rest were added.

Artpile is free software under the [GNU General Public License v3.0](LICENSE), like the project it's based on. You may use, change and share it under the same license. It comes without any warranty. The parts made by others that are in the download are listed in [THIRD-PARTY-LICENSES.txt](THIRD-PARTY-LICENSES.txt).

"Civitai" is the name of its owner's service and is only used here to say what Artpile works with.
