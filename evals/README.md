# AI check (promptfoo)

When the office adds a new product, the app asks Gemini seven yes/no questions about it (strong smell, picks up smells,
ripening gas, raw meat or fish, eaten uncooked, medicine). The answers decide which goods may share a truck, so this
checks them on 25 products an Indian cold-chain office would add, each with the answers it must get right.

Run it from this folder (it needs Node.js, Python and a Gemini key; about 25 small requests):

```
$env:GEMINI_API_KEY = "your key"          # PowerShell;  export GEMINI_API_KEY=...  on Mac/Linux
npx promptfoo@latest eval
npx promptfoo@latest view                  # the results, side by side, in the browser
```

- The question is read from `backend/app/ai.py`, so a change there is tested as it is.
- Same model and settings as the app (`gemini-2.5-flash`, temperature 0, JSON answer). Change `providers` to try another model.
- Add a product to `cases.yaml` with only the answers that are certain for it.
