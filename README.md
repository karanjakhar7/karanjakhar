# karanjakhar.net

[Personal site](https://karanjakhar.net/) · [Writing archive](https://karanjakhar.net/blog/) · [RSS](https://karanjakhar.net/feed.xml)

A small Python generator turns Markdown into static HTML for GitHub Pages. Jinja renders the pages, Pygments highlights code, and browser JavaScript adds search, the appearance controls and the background effects. Reading and navigation work without a server-side application.

## Preview a change

From this checkout, use Python 3.11+ and uv.

```sh
uv sync --frozen
uv run python build.py --clean --serve
```

Open [the local preview](http://localhost:8000). Rebuild after edits. Add `--port 8010` if needed. `--clean` replaces the generated `output/` directory. Keep original files under `content/` and `themes/`.

## Write a post

```sh
uv run python scripts/new_post.py "What a successful exit code misses"
uv run python build.py --clean --drafts --serve
```

The helper creates a draft in [content/blog](content/blog/). Edit the title, date, summary, category and two to four tags. The template already supplies the page title, so start sections at `##`. A post needs a date. A future date alone does **not** hide it.

- Use **Note to Self** for personal essays and observations, **Engineering** for technical writing and **Projects** for project write-ups.
- Legacy categories and archive links still work. Notions and Philosophy resolve to Note to Self. Work resolves to Projects.
- **Projects** posts appear in Selected Projects, with pinned projects first. The archive and feed always show the newest posts first.
- To pin essays in Writing, list their slugs in display order under `pinned_writing` in [config.yaml](config.yaml). The homepage fills up to four slots, starting with those pins, then any essays marked `pinned: true`, then the newest remaining essays. Set `pinned_writing: []` to clear the list.
- Add multiple topics with `tags: [LLMs, Pipelines]`. Readers can combine a category, search text and any number of tags. A post must match every selected tag. Try [LLMs and Pipelines](http://127.0.0.1:8000/blog/?tag=LLMs&tag=Pipelines) locally.
- The filename supplies the default slug. Keep published slugs stable. The canonical path is `/blog/{slug}/` and the old `/{filename}.html` path redirects.
- Put images under [content/assets](content/assets/) and reference them as `/assets/…`. Include descriptive alt text.

Set `draft: false` when ready. Always clean after a draft preview so old HTML cannot linger in the output folder.

## Find the right file

| Change | Source |
| --- | --- |
| Identity, links, titles, theme and social image | [config.yaml](config.yaml) |
| About and Contact | [content/pages](content/pages/) renders into `/#about` and `/#contact`. Both source files are required. |
| Home cards, archive, posts, terminal and 404 | [Jinja templates](themes/minimal/templates/) |
| Layout, plain view and animations | [Theme assets](themes/minimal/static/) |
| Frontmatter, ordering, redirects, metadata, RSS and sitemap | [build.py](build.py) |

## Check a release

```sh
uv run python -m unittest discover -s tests
uv run python build.py --clean
```

Check the archive and homepage listings, open the new post on a narrow screen and follow its internal links. Verify the canonical URL, feed order and sitemap. Try the archive in both appearance modes.

[Build Check](.github/workflows/build-check.yml) builds pull requests and watches the push branches listed in the workflow. Run the clean build locally before pushing directly to `master`.

## Publish

Review `git status --short` and commit everything intended for publication, including new files. When ready to publish, run [`./scripts/deploy.sh`](scripts/deploy.sh). It creates a timestamped `deploy-*` tag and **pushes the branch and tag**. The script checks tracked changes only. Untracked drafts stay local.

The [deployment workflow](.github/workflows/deploy.yml) also supports a manual run. It builds without drafts and publishes `output/` to `gh-pages`. [CNAME](CNAME) defines the custom domain. Verify the published article, [sitemap](https://karanjakhar.net/sitemap.xml) and RSS feed after the workflow finishes.
