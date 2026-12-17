# Captures App Store (iPhone 6,9 pouces, 1320 × 2868)

Pages du site telles que l'app les affiche (`window.ReactNativeWebView`, onglet Coaching natif),
sur les données synthétiques de `tests/browser/loading_preview.py`, à 440 × 956 points × 3.

```sh
python -m uvicorn tests.browser.loading_preview:app --host 127.0.0.1 --port 8891
DPR=3 PFX=hi node mobile/store/shoot.cjs   # écrit /tmp/shots/hi0..3.png
```

Le nom de la course de la fixture (« Course test UX ») est remplacé à l'image par « Trail du Semnoz ».
