# RAR Unpacker

**Finds every RAR set in your folders, checks it, and extracts it with 7-Zip — even across a whole NAS.**

Made by **Wrasko Games** · [Join the Wrasko Games Discord](https://discord.gg/nkxkg4PWa) for updates, feedback and bug reports.

---

RAR Unpacker walks through a folder (and all its subfolders), finds RAR sets and extracts them with 7-Zip.
It is made for big download folders full of multi-volume releases, where unpacking each set by hand takes forever.

- Understands both old-style sets (`name.rar` + `name.r00`, `name.r01` … `.s00` after `.r99`) and new-style sets (`name.part01.rar` …), plus single `.rar` files.
- Skips sets with missing volumes and tells you which ones are missing.
- Checks every volume against the `.sfv` file, if there is one, and tells you exactly which volume is damaged.
- Checks that there is enough free space before extracting.
- Extracts to a temporary folder first and only moves the files into place when 7-Zip finishes without errors, so a failed set never leaves half-written files behind.
- Remembers which sets have been extracted (`unpacked.json`), so it can safely be run again and again on the same folders.
- Can delete or move the rar files afterwards — but only for sets that were extracted without errors.
- Works with network paths such as `\\NAS\Share`.
- Pure Python standard library, no extra packages.

## Getting started

1. Install Python 3.8 or newer (tick **Add to PATH** on Windows).
2. Install [7-Zip](https://www.7-zip.org/). The program finds it in `C:\Program Files\7-Zip` by itself.
3. **Drag a folder onto `test.bat`.** It lists every set it finds and checks them against `.sfv`, without extracting anything.
4. If that looks right, **drag the same folder onto `start.bat`** to extract.

You can also double-click `start.bat` to go through the folders listed under `roots` in `config.json`.

From the command line:

```
python rar_unpacker.py "D:\Downloads"          extract
python rar_unpacker.py --test "D:\Downloads"   show what would happen
python rar_unpacker.py --again "D:\Downloads"  extract again, even sets marked as done
```

Everything is also written to `log.txt`.

## Settings (`config.json`)

| Key | Meaning |
|---|---|
| `roots` | Folders used when you double-click `start.bat`. In JSON every `\` must be written as `\\`, e.g. `"D:\\Downloads"` |
| `sevenzip` | Path to `7z.exe`. Empty = find it automatically |
| `destination` | `"same"` = extract into the same folder as the rar files, `"subfolder"` = a separate folder per set |
| `check_sfv` | `true` = check volumes against `.sfv` before extracting. `false` = skip it (faster; 7-Zip still detects damaged archives, but won't say which volume is bad) |
| `after_success` | `"keep"` = keep the rar files, `"move"` = move them to a `_rar_done` folder, `"delete"` = delete them |
| `exclude_dirs` | Folder names that are skipped |

`after_success` only touches sets that 7-Zip extracted without errors or warnings. Failed sets are always left alone.

If an extracted file already exists with the same size, the existing file is kept.
Password-protected archives are skipped with a message.

## Files

| File | Contents |
|---|---|
| `rar_unpacker.py` | The program |
| `config.json` | Settings |
| `start.bat` | Extract (double-click, or drag a folder onto it) |
| `test.bat` | Test run — nothing is extracted or deleted |

## Tips

- Extracting from a NAS over the network means every set is read and written back over the network. Expect roughly the speed of your network.
- If you back up the same folders to the cloud, pause the backup until the unpacking is done, so you don't upload both the rar files and the extracted files.

## Community

Questions, ideas or bugs? Come say hi on the **[Wrasko Games Discord](https://discord.gg/nkxkg4PWa)**.

## License

Released under the [MIT License](LICENSE). You are free to use, modify and share it — just keep the copyright notice.

© 2026 Wrasko Games
