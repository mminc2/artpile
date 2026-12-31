<p align="center"><img src="docs/icon.png" width="96" alt=""></p>
<h1 align="center">Artpile</h1>
<p align="center">An unofficial Windows downloader and library for images and videos from Civitai.</p>
<p align="center"><a href="../../releases/latest"><b>Download the latest version</b></a> · <a href="#how-to-use-artpile"><b>See how it works</b></a></p>

![Everything downloaded from one creator in Artpile, with the details of the chosen picture](docs/library.png)

> **Unofficial.** Artpile is not made by, connected to or approved by Civitai.
>
> **18+.** Depending on the ratings you choose, it can download adult content.

## Why I made it

One of the best ways to learn is to look at how other people made their images. Many images on Civitai still have the whole workflow inside the file, with the prompt and all the settings. I wanted to download those, use them as a base to experiment with, and build my own workflows from other people's examples.

I was using [CivitAI_Image_grabber](https://github.com/Confuzu/CivitAI_Image_grabber) by Confuzu for this. It does the job, but I didn't like running it from the command prompt, and I wanted it to do more. So, with that tool as my inspiration, I created Artpile.

## What it does

- **Learn from workflows.** If the creator left the ComfyUI workflow in the image, you get it with the download.
- **Download** everything from a creator, a model, single versions of a model, or a tag. Separate several with commas, or paste a Civitai link.
- **Choose what you get**: images, videos or both, original or smaller files, content rating, period, base model and tags to exclude.
- **Get only what's new.** Artpile remembers what you have, and "Get new" fetches newer posts from the creators in your library.
- **Browse your library** by creator, model, version and tag, search by words from the prompt, and give files a heart.
- **See how it was made**: prompt, settings, tags, models and LoRAs, also saved as a text file next to each picture if you want.
- **Find duplicates** and send the extra copies to the Recycle Bin.

It runs from its own folder: no installer, no account, no ads and no tracking.

## How to use Artpile

### Step 1: Get Artpile running

You need Windows 10 or 11 (64-bit).

1. Go to the [latest release](../../releases/latest) and download `Artpile-1.0.1-windows.zip`.
2. Right-click the zip and choose **Extract All**. Pick a folder you can save files in, such as Documents. Don't start Artpile from inside the zip.
3. Open `Artpile.exe`.

**Windows may warn you** that it doesn't know the program, because Artpile isn't signed with a paid certificate. Some antivirus programs can do the same. The full source code is here, so you can check it or [build it yourself](#building-it-yourself). Each release also lists the checksum of the zip.

### Step 2: Add your Civitai API key (Optional)

Artpile works without a key, but I recommend adding your own. Civitai's terms ask apps to use each person's own access.

1. Create an API key in your account settings on Civitai.
2. In Artpile, click **More options**.
3. Paste the key in the **Civitai API key** box.

Your key is stored encrypted on your PC and only sent to Civitai. Never share it with anyone, also not in a bug report.

![The save folder, limits, API key and other options](docs/tutorial/more-options.png)

You can also choose here where your files are saved. Tick **Include metadata** if you want a text file with the prompt and settings next to each picture.

### Step 3: Download from your first creator

1. Choose **Creator** at the left of the big box.
2. Type the creator's name. You can enter several, with commas between them.
3. Press **Start**.

![A creator's name in the box, with the Start button](docs/tutorial/start-a-download.png)

You can also paste a Civitai link. Artpile sees by itself whether it's a creator, a model or a tag. If a model has more than one version, you can choose the whole model or only the versions you want.

While it downloads, the creator's card in My Library slowly fills with color. Click **Activity** at the bottom to see each file's progress.

![A running download with the progress of each file](docs/tutorial/while-downloading.png)

**Tip:** some creators have thousands of posts. Set **Max files** under **More options** to 50 or so for your first try.

### Step 4: Choose what you want

The buttons under the box decide which files you get. **All ratings are on at first, including adult content**, so set the ratings before you press Start if you don't want that.

| Button | What it does |
| --- | --- |
| Images + Videos | Get both, or only one of them |
| Original / Standard | The full file, or a smaller copy up to 1024 pixels wide |
| PG to XXX | Click a rating to switch it on or off. Double-click for only that one |
| Any time | Only files from the last day, week, month or year |
| Exclude tags | Skip files with tags you don't want to see |
| Base models | Only files made with, for example, Flux or Pony |

![The list of base models to choose from](docs/tutorial/base-models.png)

For models and tags, there are two more choices under **More options**. Use **Most liked** together with **Max files** to get only the best ones, or set a minimum number of likes.

### Step 5: Browse your library

Open **My Library** to see everyone you've downloaded from. Each card shows their newest pictures.

![A creator's card in My Library](docs/tutorial/my-library.png)

Click a name to open everything you have from that creator. You can sort, search, switch to a list, and make the thumbnails larger or smaller.

![Everything downloaded from one creator](docs/library.png)

### Step 6: See how a picture was made

Click a picture to see its details on the right. Double-click it for the large view, with the prompt, settings, tags, models and LoRAs. You can copy the prompt and settings, and open the page of each model or LoRA on Civitai.

![The large view with the prompt, settings, tags and resources](docs/details.png)

Use the left and right arrow keys to go to the next picture. Videos play here too.

**Use the workflow yourself.** Click **Show in folder** and drag the image into ComfyUI. If the workflow is in the file, it opens with the settings and prompt that were used, so you can change things and make it your own. For images made with Automatic1111 or Forge, use the **PNG Info** tab there to read the prompt and settings.

Keep **Quality** on **Original** for this, because the smaller copies may not have the workflow in them.

Not everything is always there. Some creators don't share their prompt, and some images have no workflow inside. You'll find workflows most often in PNG files.

### Step 7: Get new posts

This is my favorite part. Point at a card in My Library and click **Get new**. Artpile asks what you want:

- **Newer posts only** is quick, and what you'll use most.
- **Everything, skip files I have** fills any gaps.
- **Everything, overwrite files I have** downloads it all again.

![The Get new window with its three choices](docs/tutorial/get-new.png)

To update several creators at once, tick their cards first.

### Step 8: Keep your favorites

Point at any picture and click the heart in its corner. You'll find all of them together under **Favorites**.

![The Favorites tab](docs/tutorial/favorites.png)

### Step 9: Clean up duplicates

If you download from a creator and also from a tag, you can end up with the same picture twice. Click **Find duplicates** in My Library. You see both files next to each other, and you decide which one goes.

![Find duplicates, with the files to keep and to remove](docs/tutorial/find-duplicates.png)

Removed files go to the Recycle Bin, so you can still get them back.

The pictures in these screenshots are by MMINC, the maker of Artpile. They are not covered by Artpile's license.

## Handy shortcuts

| Keys | What they do |
| --- | --- |
| Ctrl+1, Ctrl+2, Ctrl+3 | Open Downloads, My Library or Favorites |
| Ctrl+F | Search |
| F | Add a picture to your favorites, or take it off |
| Arrow keys | Go through your pictures |
| Space | Play or pause a video in the large view |

The [manual](docs/manual.txt) has all of them, and explains every option.

## Questions you may have

**Does it cost anything?** No. It's free and open source.

**Does it download checkpoints and LoRAs?** No, only images and videos.

**Does it work on Mac or Linux?** No, it's made for Windows.

**Some downloads fail. What can I do?** Lower **Downloads at once** under **More options**, and click **Retry** in **Activity** to try those files again.

**Can I move my library?** Unless you choose another place, your files are saved in the app's own folder. Move that whole folder, and everything goes along.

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
