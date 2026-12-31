# Changes

## 1.0.1

Find duplicates:

- **Stop** now works while files are being moved to the Recycle Bin. In 1.0.0 it did nothing there.
- Files leave the list as they are moved. After Stop, the program checks the disk and shows only the duplicates that are left.
- "Same post saved twice" compares the start, middle and end of each file instead of the whole file. "Any identical files" still compares whole files.
- Files are moved folder by folder, which is faster on a hard disk.

## 1.0.0

The first public version.
