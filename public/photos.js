// Create a gallery only when the visitor opens the room's photo panel.
function photoToggle(label, urls, row) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'photo-toggle';
  button.textContent = 'Photos';
  button.setAttribute('aria-label', 'Photos of ' + label);
  button.setAttribute('aria-expanded', 'false');
  let panel;
  button.onclick = () => {
    if (panel) {
      panel.hidden = !panel.hidden;
      button.setAttribute('aria-expanded', String(!panel.hidden));
      return;
    }
    const gallery = document.createElement('div');
    gallery.className = 'gallery';
    if (row.tagName === 'TR') {
      panel = document.createElement('tr');
      panel.insertCell().colSpan = 4;
      panel.cells[0].append(gallery);
      row.after(panel);
    } else {
      panel = gallery;
      row.append(panel);
    }
    button.setAttribute('aria-expanded', 'true');
    const caption = document.createElement('div');
    caption.className = 'photo-caption';
    caption.setAttribute('role', 'status');
    const frame = document.createElement('div');
    frame.className = 'photo-frame';
    gallery.append(frame, caption);
    let current = 0;
    function show(index) {
      current = (index + urls.length) % urls.length;
      const image = new Image();
      const title = label + ' · Photo ' + (current + 1) + ' of ' + urls.length;
      image.alt = title;
      image.referrerPolicy = 'no-referrer';
      image.hidden = true;
      frame.replaceChildren(image);
      caption.textContent = 'Loading photo…';
      image.onload = () => {
        if (!frame.contains(image)) return;
        image.hidden = false;
        caption.textContent = title + ' · UC Davis Registrar';
      };
      image.onerror = () => {
        if (frame.contains(image)) caption.textContent = 'Photo unavailable. Check the Registrar’s room page.';
      };
      image.src = urls[current];
    }
    if (urls.length > 1) {
      for (const direction of [-1, 1]) {
        const control = document.createElement('button');
        control.type = 'button';
        control.textContent = direction === -1 ? '‹' : '›';
        control.setAttribute('aria-label', direction === -1 ? 'Previous photo' : 'Next photo');
        control.onclick = () => show(current + direction);
        gallery.append(control);
      }
    }
    show(0);
  };
  return button;
}

for (const cell of document.querySelectorAll('td[data-photos]')) {
  cell.replaceChildren(photoToggle(cell.dataset.room, JSON.parse(cell.dataset.photos), cell.closest('tr')));
}
