# Look at files

English · [中文](../../zh/guides/preview-files.md)

Pictures, documents and web pages your agents make open in the workbench; there is no branch to fetch. There are three ways in:

- **"Files" in the sidebar** shows the whole project. It opens the agents' newest code and can switch to "Main branch". Files that agents added or changed are marked "new" and "edited".
- **The conversation** shows pictures, sound and films directly, and the beginning of a new Markdown document. File names in the orchestrator's replies open too. A task's own conversation has the files that task made.
- **"See changes"** lists every changed file; "Preview" shows how it looks. A changed picture or web page can be shown "Before and after, side by side".

You see files that are committed to git, and you cannot edit them here. The "⋯" menu of a file has:

- **"Have an agent change this file"**: its name goes into the message box, and you write what to change.
- **"Open in VS Code"**, or Cursor; on Windows without either, Notepad. Only on the computer BrainSwat runs on, and only for text files. It opens the copy in your own folder, so a file an agent added is there only after you deliver.

How tabs work is in [Working in the workbench](workbench.md#tabs-and-split-view).

**You need** an open project. Office files need LibreOffice, which one click installs.

## What can be shown

| Type | Limit |
| --- | --- |
| Pictures (PNG, JPG, GIF, WebP, AVIF, BMP, ICO, SVG) | 50 MB |
| PDF | 100 MB |
| Markdown, plain text | 2 MB, 1 MB |
| Web pages (HTML) | 5 MB |
| Audio, video | 500 MB, 2 GB |
| Word, Excel, PowerPoint (needs installing, see below) | 50 MB |

Other types and larger files can be downloaded, both the version before and the one after. Which audio and video formats play depends on your browser.

## Markdown

The workbench shows Markdown laid out, with the project's own pictures. A link to another file opens it in a tab of its own. Pictures on the web appear as links, so reading a file never contacts another site. The HTML tags READMEs use for layout are laid out too; other tags, such as scripts, are shown as text.

## Web pages

Agents write these pages, so they open in an isolated frame that cannot read your sign-in or act in BrainSwat. By default scripts run and the network is off. You can turn scripts off, or allow https sites; the choice lasts for that one preview. Project files a page refers to are included; files its scripts load later are not.

## Office documents

If LibreOffice is installed on this computer, BrainSwat finds it, converts a test document, and uses it when that works. There is nothing to do for you.

Otherwise open an Office file and click "Download and install LibreOffice", or click the download button of LibreOffice under "[Computers](computers.md)" at the bottom left. BrainSwat downloads it from LibreOffice's official site, compares its checksum, and puts it into its own data directory: no administrator password, and no new entry in the system's list of programs. It is put into use only after a test document converts.

| System | Download | Takes about |
| --- | --- | --- |
| Windows 10, 11 | about 349 MB | 970 MB |
| macOS | about 290 MB | 900 MB |
| Linux, WSL (glibc 2.28 or newer) | about 200 MB | 750 MB |

- You can close the page while it downloads, and cancel at any time. After a lost connection the download goes on where it was, also when you click again after BrainSwat was restarted.
- Once installed, "Remove" in its "⋯" deletes only the copy BrainSwat downloaded. A LibreOffice you installed yourself stays; it is only no longer used.
- On Linux, system libraries and a Chinese font, if missing, come from the system's own apt sources and also stay in the data directory. On a distribution without apt, first install the libraries the message names.
- Installing on macOS and on ARM64 computers has not been tried yet. If it does not work, get LibreOffice from [libreoffice.org](https://www.libreoffice.org/download/) yourself; BrainSwat finds it.

Files are converted to PDF on the computer that runs BrainSwat and are not uploaded. Macros and outside links in a document do nothing. The first opening takes a few seconds, up to twenty; after that it is immediate. Spreadsheets appear as printed pages, and the layout may differ slightly from Office.

## Next

- [Working in the workbench](workbench.md): tabs, conversations and shortcuts
- [Checks and review](verification.md): approve what you looked at or send it back
