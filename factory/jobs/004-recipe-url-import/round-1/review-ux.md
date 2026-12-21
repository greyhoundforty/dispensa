VERDICT: PASS

Reviewed `git diff main...factory/004-recipe-url-import` for `static/recipes.js` and `README.md` (the user-facing parts), plus the error strings in `recipes.py`. I read the code only. I did not run the UI in a browser.

## Acceptance criteria (AC10) as a phone user
- **Taps:** Recipes tab, **Import from URL**, paste, **Import**, review, **Save**. That is the minimum for a flow that must be reviewed before saving. The URL field is `type="url"`, so phones show the URL keyboard. The dialog's first focusable control is the URL input.
- **Nothing is saved on import.** **Cancel** reuses the existing `cancelButton` and discards the draft. **Save** uses the existing `POST /api/recipes` path.
- **Loading:** the **Import** button is disabled and reads "Importing…" while the request runs. It is re-enabled in `finally`, so a failure leaves the user able to retry.
- **Errors:** they appear inline in the dialog's `role="alert"` paragraph (`run()` picks the open dialog's alert). The server messages are plain sentences and mostly say what to do:
  - "Enter a web address starting with http:// or https://" (`recipes.py:214`)
  - "The website took too long to respond" (`recipes.py:241`)
  - "That page is too large to import" (`recipes.py:187`)
  - "The website answered with status 404" (`recipes.py:230`)
- **Empty and partial results:** a draft with no ingredients gets one blank row (`static/recipes.js:112`). A missing name leaves the required Name field empty, so the user is told to fill it. Servings default to 2.
- **Accessibility:** every input has a visible `<label>`. There are no icon-only controls. Buttons keep the app's existing 11px padding, giving a tap target of about 44px. The dialog is native `<dialog>`, so Esc and focus trapping work. Copy is sentence case. No expense, price or cost fields were added, so the app scope is respected.

## Findings
None that block.

## Notes (minor, optional)
1. `static/recipes.js:82`: a pasted address without a scheme (for example `example.com/pasta`) is stopped by the browser's built-in `type="url"` message, which varies by browser. Consider `novalidate` on the form plus the server's existing "Enter a web address starting with http:// or https://" message, or a hint line under the field.
2. `static/recipes.js:90-97`: if the user presses Esc or **Cancel** while an import is running, the editor still opens when the response arrives, which is surprising. Consider ignoring the result if `editor.open` is false when it resolves.
3. `static/recipes.js:104`: an imported draft opens as "New recipe" with nothing saying it came from a web page. Consider a short line such as "Imported from the web. Check amounts and units, then save." so users know to review. Amounts and units are parsed heuristically.
4. `recipes.py:304`: "No schema.org Recipe metadata found" is exactly what AC4 requires, but it is jargon for a household user. Consider showing a friendlier line in the UI (for example "That page doesn't have a recipe we can read. Add the recipe by hand with New recipe.") while keeping the API detail unchanged.
5. `recipes.py:243`: "Could not fetch that web page" and "That address is not allowed" do not say what to try next. Consider adding "Check the address and try again" or "Try a public recipe page".
6. The previous error text in the dialog's alert stays visible while a retry runs, because `run()` only clears the global `#error`. Consider clearing the dialog alert on submit.
