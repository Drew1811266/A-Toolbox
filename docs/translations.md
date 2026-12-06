# Translating the Task library

The Task library uses its English interface copy and plug-in descriptions as translation keys. Each language has a UTF-8 JSON file bundled with the Python package. The generated HTML embeds those files for offline use. [Translation files](../src/a_toolbox/assets/locales)

The browser remembers a choice for the local library when it can save preferences. Browsers handle storage for local files differently. If storage is blocked, the language still switches and Settings explains that the choice applies to this visit. [Browser storage for local files](https://developer.mozilla.org/en-US/docs/Web/API/Window/localStorage#description)

To improve a translation, edit the value for its English key. Keep placeholders such as `{count}`, `{provider}`, and `{model}` wherever the translated sentence needs them. Keep identifiers, command arguments, and configuration keys verbatim so that a reader can use the instructions. For example, the task title can say **Générer des sous-titres en anglais** while the callable tool is `media_generate_subtitles`.

For a new language, copy an existing JSON file, name it with the language tag, and register that tag and its native name in `LANGUAGES`. Use the new language’s singular and plural forms for the result count. An English key also serves as the fallback for plug-in wording that has no translation. [Language registration](../src/a_toolbox/catalog.py)

Run the catalog tests, regenerate the checked-in example, and open your library to inspect the result.

```sh
uv run --no-sync python -m pytest -q tests/test_catalog.py tests/test_catalog_browser.py
uv run --no-sync python docs/design/preview.py
uv run --no-sync a-toolbox tasks
```
