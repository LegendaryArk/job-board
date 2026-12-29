# Internship board

One local board for internships from company career pages, community lists, startups and job sites. Filter and sort them, track your applications, and tailor your resume and cover letter to each one. It started with firmware, embedded and robotics roles, and also covers software, AI, hardware, product, business and quant.

Everything runs and stays on your computer.

## Run it

You need Python 3.10 or newer.

```bash
git clone <this repo> && cd job-board
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/jobboard
```

On Windows, use `.venv\Scripts\` in place of `.venv/bin/`. Your browser opens at http://127.0.0.1:8770. Pick your fields, terms and locations, and add a resume. Your board fills within seconds from the shared daily update, then checks the live sources itself. After that, it refreshes every 6 hours while the app is open, or when you press **Refresh**.

### Optional extras

`.venv/bin/jobboard doctor` shows what is installed and how to add what is missing.

| For | You need |
|---|---|
| Tailored resumes and cover letters | A Claude API key: `cp .env.example .env` and add it. Billed to your own account, about 10¢ per resume and 30 to 60¢ per first letter to a company. |
| Resume PDFs | LaTeX with `latexmk` |
| Cover letter PDFs | LibreOffice |
| Browser sites | Google Chrome |

## Where jobs come from

- **Community lists:** 20 internship lists on GitHub, including Simplify, Vansh, SpeedyApply, two Canada-wide lists, and lists for business, quant and cybersecurity. `config/sources.yaml` has them all.
- **Company job boards:** Greenhouse, Lever, Ashby, SmartRecruiters and Workable. The app learns new boards from every link it sees, so this list grows by itself.
- **Amazon** and **Hacker News "Who is hiring"**.
- **Startups:** Y Combinator companies that are hiring, and funding news from sites such as TechCrunch, Crunchbase News, BetaKit and The Robot Report. The app looks on their websites for a job board to follow.
- **Browser sites:** Settings → Check browser sites opens a normal Chrome window and reads career pages that don't work any other way.
- **Clipper:** a bookmark that saves whatever job page you are on. Use it for LinkedIn, Handshake, and companies that block automated access, such as Tesla and AMD. You can drag it to your bookmarks bar from Settings.

The app doesn't disguise itself or solve CAPTCHAs. If a site refuses, it is marked as blocked and left alone. Settings → Sources shows what worked.

To follow more companies, edit `config/companies.yaml`.

## Resume builder

The **Resume** tab keeps everything you could put on a resume in one library, and builds resumes from it.

- **Import:** choose resumes you've added, or give a folder of `.tex` files. Each one becomes a saved resume. Entries they share are merged, and different wording is kept as versions. Your files are only read.
- **Check what you want:** sections, entries, bullets and single skills can all be switched on or off and reordered. The PDF updates as you go.
- **Versions:** any entry can have several versions with their own bullets and heading. Each resume picks which one it uses.
- **Several resumes:** keep one per kind of job. Editing an entry updates every resume that uses it.
- **Fit to one page:** tightens spacing, then text size. It never removes anything.
- **Use for job matching and tailoring:** job scores then use that resume's skills, and tailoring can start from it and draw on your whole library.

The preview needs LaTeX. Without it you can still download the `.tex` file.

## Automatic updates

Two GitHub Actions workflows keep the data current. Both can also be started by hand from the Actions tab.

**Refresh postings** runs daily. It checks every source, adds new postings, and marks old ones closed:
- A posting closes after it is missing from its source twice in a row. The company's own board outranks community lists.
- If only community lists have a posting, its link is opened every few days. It closes when the page is gone on two separate days.
- If a company deletes its job board, that board stops counting.

Results go to the [`data` branch](../../tree/data), with a summary of each source. Everyone's app syncs from there. The file has no descriptions and nothing personal. If open postings suddenly drop by more than 40%, nothing is published, because that usually means something broke.

**Check sources** runs weekly and commits its changes to `config/sources.yaml`:
- A source that fails two weekly checks in a row is retired. That means it is unreachable, empty, or has nothing newer than 45 days.
- It searches GitHub for new internship lists and adds up to three a week. A list needs at least 100 stars, 40 open postings, recent activity, links that go to employers and mostly still work, and 25 postings nobody else had.
- It looks for job boards behind watchlist companies that don't have one yet.

To block a list, add its repository to `ignored`. If you fork this project, change `snapshot` in that file to your own repository.

## Match score

The score needs no AI. It weighs field (40), skills on your resume (30), term (12), location (12) and degree level (6), and lists its reasons. A posting without a description is marked "title" and capped lower. Roles for US persons only, or that don't sponsor visas, drop sharply if that rules you out.

## Tailoring

Add every version of your resume. LaTeX files work directly, and Claude can convert PDF or Word files. For each job, Claude chooses from everything you have written, then reorders and rewords it. The app rejects any rewording that adds a number, tool, skill or name you didn't have in that entry, and keeps your original bullet instead. These checks catch most invented claims, not all of them, so read the changes before you send anything.

Your original files are only read, never changed. If you edit them, the app picks up the changes.

Cover letters use your own Word template with placeholders such as `{{company}}`, and `{{? guidance}}` where Claude should write.

The app never submits an application for you.

## Keyboard

`j` / `k` move, `s` save, `x` hide, `o` open the posting, `/` search, `?` show this list.

## Development

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest
```

Your data is in `data/` and your key is in `.env`. Git ignores both. If you change the rules in `classify.py`, `skills.py` or `normalize.py`, raise `RULES` in `pipeline.py` so stored postings are re-tagged.
