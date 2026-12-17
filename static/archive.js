(() => {
  const tools = document.querySelector('.archive-tools');
  const input = document.querySelector('#post-filter');
  const active = document.querySelector('#active-tags');
  const clear = document.querySelector('#clear-filters');
  const count = document.querySelector('#result-count');
  const empty = document.querySelector('.post-filter-empty');
  const categories = [...tools.querySelectorAll('[data-category]')];
  const aliases = new Map(Object.entries(JSON.parse(tools.querySelector('.category-options').dataset.aliases)));
  const topics = [...tools.querySelectorAll('[data-tag]')];

  // The unenhanced archive is a list of articles with plain text labels.
  document.querySelectorAll('.post-stack [data-category], .post-stack [data-tag]').forEach(label => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = label.className;
    button.textContent = label.textContent;
    Object.assign(button.dataset, label.dataset);
    label.replaceWith(button);
  });
  const choices = document.querySelectorAll('button[data-category], button[data-tag]');
  const posts = [...document.querySelectorAll('.post-stack .post-card')].map(card => ({
    card,
    category: card.querySelector('[data-category]')?.dataset.category,
    tags: new Set([...card.querySelectorAll('[data-tag]')].map(el => el.dataset.tag)),
    text: card.textContent.toLowerCase()
  }));

  let category = '';
  let selected = new Set();

  // Only typed searches are fuzzy. Avoid edit-distance matches for short terms like AI.
  function distance(a, b) {
    const row = Array.from({length: b.length + 1}, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      let prev = row[0];
      row[0] = i;
      for (let j = 1; j <= b.length; j++) {
        const old = row[j];
        row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
        prev = old;
      }
    }
    return row[b.length];
  }

  function matches(text, token) {
    if (text.includes(token)) return true;
    if (token.length < 4) return false;
    const budget = token.length < 7 ? 1 : 2;
    return text.split(/[^a-z0-9]+/).some(word =>
      Math.abs(word.length - token.length) <= budget && distance(word, token) <= budget);
  }

  function render() {
    const query = input.value.trim().toLowerCase();
    const words = query ? query.split(/\s+/) : [];
    const tags = [...selected];
    let shown = 0;
    for (const post of posts) {
      post.card.hidden = Boolean(category && post.category !== category)
        || !tags.every(tag => post.tags.has(tag))
        || !words.every(word => matches(post.text, word));
      if (!post.card.hidden) shown++;
    }
    choices.forEach(button => {
      const pressed = button.hasAttribute('data-category')
        ? button.dataset.category === category : selected.has(button.dataset.tag);
      button.setAttribute('aria-pressed', String(pressed));
    });
    active.replaceChildren();
    active.hidden = !selected.size;
    for (const tag of selected) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'tag';
      button.dataset.remove = tag;
      button.setAttribute('aria-label', 'Remove tag ' + tag);
      button.textContent = tag + ' ×';
      active.append(button);
    }
    count.textContent = shown + ' of ' + posts.length + ' posts';
    clear.hidden = !(category || selected.size || input.value);
    empty.hidden = shown !== 0;
  }

  function update(replace = false) {
    const url = new URL(location.href);
    url.hash = '';
    url.search = '';
    if (category) url.searchParams.set('category', category);
    selected.forEach(tag => url.searchParams.append('tag', tag));
    if (input.value.trim()) url.searchParams.set('q', input.value.trim());
    if (url.href !== location.href) {
      if (replace) history.replaceState(null, '', url);
      else history.pushState(null, '', url);
    }
    render();
  }

  function restore() {
    const url = new URL(location.href);
    const params = url.searchParams;
    const legacy = aliases.get(params.get('category')?.toLowerCase());
    if (legacy) {
      params.set('category', legacy);
      history.replaceState(history.state, '', url);
    }
    const requested = params.get('category')?.toLowerCase();
    category = categories.find(b => b.dataset.category.toLowerCase() === requested)?.dataset.category || '';
    const tags = new Set(params.getAll('tag').map(tag => tag.toLowerCase()));
    selected = new Set(topics.map(b => b.dataset.tag).filter(t => tags.has(t.toLowerCase())));
    input.value = params.get('q') || '';
    render();
  }

  choices.forEach(button => button.addEventListener('click', () => {
    if (button.hasAttribute('data-category')) {
      category = button.dataset.category;
    } else {
      const tag = button.dataset.tag;
      if (!selected.delete(tag)) selected.add(tag);
    }
    update();
    if (!tools.contains(button)) {
      input.focus({preventScroll: true});
      tools.scrollIntoView({block: 'start'});
    }
  }));
  active.addEventListener('click', event => {
    const button = event.target.closest('[data-remove]');
    if (!button) return;
    const index = [...active.children].indexOf(button);
    selected.delete(button.dataset.remove);
    update();
    (active.children[index] || active.lastElementChild || input).focus();
  });
  clear.addEventListener('click', () => {
    category = '';
    selected.clear();
    input.value = '';
    update();
    input.focus();
  });
  input.addEventListener('input', () => update(true));
  window.addEventListener('popstate', restore);
  window.addEventListener('pageshow', restore);
  restore();
  tools.hidden = false;
})();
