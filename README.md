# tsnh-translate-comics

Translate an English comic (`.cbz`) to Vietnamese. You get a new `.cbz` with the same pages and Vietnamese text in the speech bubbles.

## How it works

1. Unzips the pages from your `.cbz`.
2. Claude writes a pronoun guide (xưng hô) for the comic's characters, from its title. Example for Secret Wars: Doom says "ta / ngươi", Reed calls Doom "anh", captions call Doom "hắn". So characters don't all say "cậu / tớ".
3. [Comic Translate](https://github.com/ogkalu2/comic-translate) finds the speech bubbles, reads the English, erases it and redraws the art behind it.
4. Claude translates each page, following the pronoun guide.
5. The Vietnamese is written back into the bubbles, and the pages are zipped into `book (VI).cbz`.

Speed: about 6-10 seconds per page. An 800-page omnibus takes about 2 hours.

## Install (any Mac)

```bash
git clone https://github.com/seansg22/tsnh-translate-comics.git
cd tsnh-translate-comics
make install
```

This installs everything for you: Homebrew, uv (Python), Comic Translate with its models (a few GB, one time) and the Claude app. It may ask for your Mac password.

Then run `claude` once and sign in. Translation uses your Claude plan, no API key needed.

## Run

```bash
make run CBZ=path/to/book.cbz
```

When it finishes, `book (VI).cbz` is next to your file.

If you stop halfway, run the same command again. Finished pages are skipped.

Work files are kept in `work/<book name>/`:

- `guide.md`: the pronoun guide. If it's wrong, edit it, delete the `out` folder and run again.
- `out/<page>.jpg.json`: the English and Vietnamese text of each page.
- `run.log`: progress, and any page that failed.

## Tip: give the right title

The title comes from `ComicInfo.xml` inside the `.cbz`, else from the file name. A good file name like `Secret Wars (2015) #009.cbz` gives a better pronoun guide.

## Lite version (no Comic Translate)

`cbz2vi.py` is a small script that only needs tesseract and Claude. It is faster to install, but the text placement is rougher.

```bash
make install-lite
make run-lite CBZ=path/to/book.cbz
```

## Files

- `ct_run.py`: runs Comic Translate without its window.
- `claude_shim.py`: a small local server that lets Comic Translate talk to your `claude` app as if it were an OpenAI API.
- `comic-translate.patch`: a small fix for Comic Translate (it crashed when Claude added text after its answer).
- `cbz2vi.py`: the lite version.
