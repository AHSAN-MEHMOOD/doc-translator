# M1 check with a Word-authored document (2026-12-04)

Microsoft Word built a one-page report containing the constructs customers' files contain:
- a table of contents field;
- headings and a bulleted list;
- a hyperlink, a footnote, an endnote and a comment;
- a text box and an inline content control;
- a table with merged cells;
- a header, and a footer with a PAGE field;
- a tracked insertion.

The report was translated English → Urdu with the offline `--provider fake`. The fake provider maps Latin letters to Urdu letters, so the output tests layout, not translation quality. Word then reopened the result.

| Check | Original | Output |
|---|---|---|
| Paragraphs | 24 | 24 |
| Tables, footnotes, endnotes, comments | 1, 1, 1, 1 | 1, 1, 1, 1 |
| Content controls, hyperlinks, fields | 1, 1, 4 | 1, 1, 4 |
| Comment anchor (characters) | 45 | 45 |
| Opens in Word without repair | yes | yes |

Result:
- Blocks: 21 translated, 5 skipped (numbers), 0 failed.
- QA issue (1): the first table-of-contents line is cached field text. Word rebuilds it from the translated headings when fields are updated.
- Warnings (2): the legacy VML copy of the text box, and the tracked insertion that was accepted.

![original](../images/m1-word-report-en.png) ![fake Urdu output](../images/m1-word-report-fake-ur.png)

## Final review

A fresh reviewer read the whole M0+M1 branch and reported:
- 1 critical finding;
- 9 important findings.

All were fixed test-first (suite: 103 passed):
- a translation that lost all its text is now rejected, not written;
- Gemini rate limits are retried with backoff, requests time out, and the CLI exits 3 if nothing could be translated;
- XML-illegal characters are rejected before they reach the cache;
- glossary terms missing from a translation are listed in QA;
- hyperlink and cross-reference field text is translated, and other field text is listed in QA;
- data-bound content controls show the translation;
- equations, comment ranges and bookmarks stay where they were in the sentence;
- tracked moves are translated;
- comments are translated;
- complex-script bold, italic and size carry over when translating RTL → LTR.
