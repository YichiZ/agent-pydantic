# Tidelog Cheat Sheet

## Setting up

tidelog is a small command line program that stores water levels in a file.

```
# make a new log; fails if the file exists
tidelog init harbour.tl

# add a reading: level in cm, then the time
tidelog add harbour.tl 312 --at 2025-03-01T06:00

# import many readings; -n only shows what WOULD be imported
tidelog import harbour.tl readings.csv -n
```

Leave out `-n` to really import the file.

## Looking at data

```
# last 10 readings
tidelog show harbour.tl

# last 50 readings, newest first
tidelog show harbour.tl -c 50 -r

# only readings above 400 cm
tidelog show harbour.tl | awk '$2 > 400'
```

The columns are time, level, station. (Column 1 is the time, column 2 the level.)

## Deleting

```
# remove readings older than 90 days. NO undo!
tidelog prune harbour.tl --older 90

# same, but keeps a copy in harbour.tl.bak
tidelog prune harbour.tl --older 90 --backup
```

`--force` skips the question "Are you sure?". It does not switch off the backup.

## Exit codes

0 means success, 1 means bad input, 2 means that the file is locked by another process, 3 means that the disk is full. Only code 2 is worth retrying.

## In a script

```
#!/bin/sh
# nightly.sh: import, then prune
set -e            # stop at the first error
tidelog import harbour.tl /data/today.csv
tidelog prune harbour.tl --older 365 --backup
```

Because of `set -e`, the old readings are not pruned if the import fails.
