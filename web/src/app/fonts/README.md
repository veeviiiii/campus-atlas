# Fonts

Bundled so the site builds and runs with no network (demo safety). Latin subsets only: every
question in the packs is Latin text outside its LaTeX, and KaTeX ships its own maths fonts.

| File | Font | Licence |
|---|---|---|
| `inter-latin.woff2` (variable, 400-600 used) | [Inter](https://github.com/rsms/inter) | [OFL-inter.txt](OFL-inter.txt) |
| `space-grotesk-latin.woff2` (variable, 500-700 used) | [Space Grotesk](https://github.com/floriankarsten/space-grotesk) | [OFL-spacegrotesk.txt](OFL-spacegrotesk.txt) |
| `ibm-plex-mono-400-latin.woff2`, `ibm-plex-mono-500-latin.woff2` | [IBM Plex Mono](https://github.com/IBM/plex) | [OFL-ibmplexmono.txt](OFL-ibmplexmono.txt) |
| `silkscreen-700-latin.woff2` | [Silkscreen](https://github.com/googlefonts/silkscreen) | [OFL-silkscreen.txt](OFL-silkscreen.txt) |

All four are under the SIL Open Font License 1.1. The files are the Latin subsets served by Google
Fonts, unmodified apart from the file names.

## The link-preview card's copies (`*.ttf`)

The card (`app/og.png/route.tsx`) is drawn by next/og, which reads only TTF, OTF or WOFF and no
variable fonts. So it has its own copies of two of the fonts above, the same glyphs as plain TTF files,
the variable one fixed at the weight the card uses (same licence):

| File | Made from |
|---|---|
| `space-grotesk-500.ttf`, `space-grotesk-700.ttf` | `space-grotesk-latin.woff2` at weight 500 and 700 |
| `ibm-plex-mono-400.ttf`, `ibm-plex-mono-500.ttf` | `ibm-plex-mono-400-latin.woff2`, `ibm-plex-mono-500-latin.woff2` |

Made with [fontTools](https://github.com/fonttools/fonttools) (`pip install fonttools brotli`), in this folder:

```
fonttools ttLib.woff2 decompress space-grotesk-latin.woff2 -o space-grotesk.ttf
fonttools varLib.instancer space-grotesk.ttf wght=500 --update-name-table -o space-grotesk-500.ttf
fonttools varLib.instancer space-grotesk.ttf wght=700 --update-name-table -o space-grotesk-700.ttf
fonttools ttLib.woff2 decompress ibm-plex-mono-400-latin.woff2 -o ibm-plex-mono-400.ttf
fonttools ttLib.woff2 decompress ibm-plex-mono-500-latin.woff2 -o ibm-plex-mono-500.ttf
```

(then delete the in-between `space-grotesk.ttf`).
