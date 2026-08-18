# Real run evidence destination

The workflow creates one folder per actual run here:

```text
<run_id>/
  manifest.json
  captures/<capture_id>/revision_###/
    raw_image.bmp
    annotated_image.png
    review.json
```

This README is only a directory placeholder. It is not a run manifest and is
ignored by evidence discovery. Real run folders remain untracked and can be
copied between the machine and this checkout without changing their relative
paths.
