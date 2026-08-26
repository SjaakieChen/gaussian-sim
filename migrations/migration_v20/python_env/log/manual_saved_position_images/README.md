# Manual-save archive destination

The read-only manual-save sequence writes here on both the development copy
and the machine:

```text
<save_label>/copy_###_<timestamp>/
  image.bmp
  metadata.json
```

`layout_placeholder.json` records every canonical label and the exact relative
path templates. It is not a saved image and is never considered evidence.
Once a real current-contract manual save exists for a capture, the offline demo
can select it automatically without changing any path.
