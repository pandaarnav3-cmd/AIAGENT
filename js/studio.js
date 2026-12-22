/* PANDAOX AI Studio Frontend
 * Modules: AI PPT Maker (PptxGenJS), AI Docs Maker, and Plan-Based Q&A -> DOCX/PDF Converter.
 */
(() => {
  const PPT_THEMES = {
    midnight: { bg: '0F172A', card: '1E293B', text: 'F8FAFC', sub: 'CBD5E1', accent: '6366F1', cssBg: 'linear-gradient(135deg,#0f172a,#1e1b4b)', cssText: '#f8fafc', cssAccent: '#818cf8' },
    ocean:    { bg: '0B2533', card: '123C4E', text: 'F0FDFA', sub: '99F6E4', accent: '14B8A6', cssBg: 'linear-gradient(135deg,#0b2533,#115e59)', cssText: '#f0fdfa', cssAccent: '#2dd4bf' },
    emerald:  { bg: '06281E', card: '0E3F30', text: 'ECFDF5', sub: 'A7F3D0', accent: '10B981', cssBg: 'linear-gradient(135deg,#06281e,#065f46)', cssText: '#ecfdf5', cssAccent: '#34d399' },
    sunset:   { bg: '2B1320', card: '4C1D2F', text: 'FFF1F2', sub: 'FECDD3', accent: 'FB7185', cssBg: 'linear-gradient(135deg,#2b1320,#7f1d1d)', cssText: '#fff1f2', cssAccent: '#fb7185' },
    royal:    { bg: '1B1238', card: '2E1065', text: 'F5F3FF', sub: 'DDD6FE', accent: 'A855F7', cssBg: 'linear-gradient(135deg,#1b1238,#4c1d95)', cssText: '#f5f3ff', cssAccent: '#c084fc' },
    minimal:  { bg: 'FFFFFF', card: 'F1F5F9', text: '0F172A', sub: '475569', accent: '2563EB', cssBg: 'linear-gradient(135deg,#ffffff,#eef2ff)', cssText: '#0f172a', cssAccent: '#2563eb' },
  };

  const ST = {
    status: null,
    pptDeck: null,
    pptIndex: 0,
    pptPreviewIdx: 0,
    docId: null,
    trFile: null,
    qaSelectedEl: null,
    qaStatus: null,
  };

  const esc = s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));

  const MAX_STUDIO_FILE_BYTES = 5 * 1024 * 1024;

  function validateStudioFile(file) {
    if (!file) return true;
    if (file.size > MAX_STUDIO_FILE_BYTES) {
      toast(`"${file.name}" exceeds the 5 MB maximum upload limit.`, 'error');
      return false;
    }
    return true;
  }

  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      if (file && file.size > MAX_STUDIO_FILE_BYTES) {
        return reject(new Error(`"${file.name}" exceeds the 5 MB maximum upload limit.`));
      }
      const fr = new FileReader();
      fr.onload = () => resolve(fr.result);
      fr.onerror = () => reject(new Error('Could not read file.'));
      fr.readAsDataURL(file);
    });
  }

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1500);
  }

  async function ensureStudioStatus() {
    if (ST.status) return ST.status;
    try {
      const res = await fetch('/api/studio/status');
      ST.status = await res.json();
    } catch {
      ST.status = { languages: [{ code: 'auto', name: 'Auto-Detect' }, { code: 'en', name: 'English' }, { code: 'hi', name: 'Hindi' }, { code: 'or', name: 'Odia' }], google_drive_enabled: false };
    }
    return ST.status;
  }

  /* =========================================================
   * MODULE 1: AI PPT MAKER (PptxGenJS)
   * ========================================================= */
  function renderSlideCanvas(el, slide, themeKey, font, deckTitle = '') {
    const th = PPT_THEMES[themeKey] || PPT_THEMES.midnight;
    el.style.background = th.cssBg;
    el.style.color = th.cssText;
    el.style.fontFamily = `${font || 'Calibri'}, sans-serif`;
    if (!slide) {
      el.innerHTML = '<div style="text-align:center;opacity:.7">No slide selected</div>';
      return;
    }
    let inner = '';
    if (slide.layout === 'title') {
      inner = `
        <div style="font-size:.82rem;letter-spacing:.12em;text-transform:uppercase;color:${th.cssAccent};font-weight:700;margin-bottom:.45rem">Presentation</div>
        <h1 style="font-size:2rem;color:${th.cssText}">${esc(slide.title || deckTitle)}</h1>
        ${slide.highlight ? `<p style="opacity:.85;font-size:1.05rem;margin:.2rem 0 0">${esc(slide.highlight)}</p>` : ''}
        ${(slide.bullets || []).length ? `<p style="opacity:.78;font-size:.95rem;margin:.6rem 0 0">${esc(slide.bullets.join(' · '))}</p>` : ''}
      `;
    } else if (slide.layout === 'two_col') {
      const left = (slide.left_col || []).map(x => `<li>${esc(x)}</li>`).join('') || (slide.bullets || []).slice(0, 3).map(x => `<li>${esc(x)}</li>`).join('');
      const right = (slide.right_col || []).map(x => `<li>${esc(x)}</li>`).join('') || (slide.bullets || []).slice(3).map(x => `<li>${esc(x)}</li>`).join('');
      inner = `
        <h2 style="color:${th.cssAccent}">${esc(slide.title)}</h2>
        <div class="ppt-two-col"><ul>${left}</ul><ul>${right}</ul></div>
        ${slide.highlight ? `<div class="ppt-highlight-box">${esc(slide.highlight)}</div>` : ''}
      `;
    } else {
      const bullets = (slide.bullets || []).map(x => `<li>${esc(x)}</li>`).join('');
      inner = `
        <h2 style="color:${th.cssAccent}">${esc(slide.title)}</h2>
        ${bullets ? `<ul style="max-width:${slide.image_url ? '56%' : '100%'}">${bullets}</ul>` : ''}
        ${slide.highlight ? `<div class="ppt-highlight-box" style="max-width:${slide.image_url ? '56%' : '90%'}">${esc(slide.highlight)}</div>` : ''}
      `;
    }
    if (slide.image_url) {
      inner += `<img src="${esc(slide.image_url)}" alt="Slide visual" class="ppt-slide-img">`;
    }
    el.innerHTML = inner;
  }

  function renderPptWorkspace() {
    const deck = ST.pptDeck;
    const hasDeck = !!(deck && Array.isArray(deck.slides) && deck.slides.length);
    ['pptPreviewBtn', 'pptSaveBtn', 'pptDownloadBtn', 'pptAddSlideBtn', 'pptDelSlideBtn'].forEach(id => {
      if ($(id)) $(id).disabled = !hasDeck;
    });
    if ($('pptSlideEditor')) $('pptSlideEditor').hidden = !hasDeck;
    if (!hasDeck) return;

    if (ST.pptIndex >= deck.slides.length) ST.pptIndex = deck.slides.length - 1;
    if (ST.pptIndex < 0) ST.pptIndex = 0;

    $('pptDeckHeading').textContent = `${deck.title} (${deck.slides.length} slides)`;
    $('pptTheme').value = deck.theme || 'midnight';
    $('pptFont').value = deck.font || 'Calibri';

    const thumbs = $('pptThumbs');
    thumbs.innerHTML = '';
    deck.slides.forEach((sl, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ppt-thumb' + (i === ST.pptIndex ? ' active' : '');
      b.innerHTML = `<span class="tn">Slide ${i + 1}</span><span class="tt">${esc(sl.title)}</span>`;
      b.onclick = () => { ST.pptIndex = i; renderPptWorkspace(); };
      thumbs.appendChild(b);
    });

    const cur = deck.slides[ST.pptIndex];
    renderSlideCanvas($('pptCanvas'), cur, deck.theme, deck.font, deck.title);

    $('peTitle').value = cur.title || '';
    $('peLayout').value = cur.layout || 'bullets';
    $('peBullets').value = (cur.bullets || []).join('\n');
    $('peLeftCol').value = (cur.left_col || []).join('\n');
    $('peRightCol').value = (cur.right_col || []).join('\n');
    $('peColsWrap').hidden = cur.layout !== 'two_col';
    $('peHighlight').value = cur.highlight || '';
    $('peNotes').value = cur.notes || '';
    $('peImgPrompt').value = cur.image_prompt || '';
    $('peRemoveImgBtn').hidden = !cur.image_url;
  }

  function syncEditorToCurrentSlide() {
    if (!ST.pptDeck || !ST.pptDeck.slides[ST.pptIndex]) return;
    const cur = ST.pptDeck.slides[ST.pptIndex];
    cur.title = $('peTitle').value;
    cur.layout = $('peLayout').value;
    cur.bullets = $('peBullets').value.split('\n').map(s => s.trim()).filter(Boolean);
    cur.left_col = $('peLeftCol').value.split('\n').map(s => s.trim()).filter(Boolean);
    cur.right_col = $('peRightCol').value.split('\n').map(s => s.trim()).filter(Boolean);
    cur.highlight = $('peHighlight').value;
    cur.notes = $('peNotes').value;
    cur.image_prompt = $('peImgPrompt').value;
    $('peColsWrap').hidden = cur.layout !== 'two_col';
    renderSlideCanvas($('pptCanvas'), cur, ST.pptDeck.theme, ST.pptDeck.font, ST.pptDeck.title);
    const activeThumb = $('pptThumbs').children[ST.pptIndex];
    if (activeThumb) {
      const tt = activeThumb.querySelector('.tt');
      if (tt) tt.textContent = cur.title;
    }
  }

  async function loadSavedPresentations() {
    try {
      const d = await api('/api/studio/ppt');
      const list = $('pptSavedList');
      list.innerHTML = '';
      if (!(d.presentations || []).length) {
        list.innerHTML = '<div class="muted small">No saved decks yet.</div>';
        return;
      }
      d.presentations.forEach(p => {
        const row = document.createElement('div');
        row.className = 'saved-mini-item';
        const openBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'link-title', textContent: `${p.title} (${(p.slides || []).length})` });
        openBtn.onclick = () => { ST.pptDeck = p; ST.pptIndex = 0; renderPptWorkspace(); };
        const delBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'btn sm danger-outline', textContent: '✕' });
        delBtn.onclick = async () => {
          const ok = await confirmModal({ title: 'Delete presentation?', message: `Delete "${p.title}"?`, confirmText: 'Delete', danger: true });
          if (!ok) return;
          await api(`/api/studio/ppt/${p.id}`, 'DELETE');
          if (ST.pptDeck && ST.pptDeck.id === p.id) ST.pptDeck = null;
          loadSavedPresentations();
          toast('Presentation deleted.', 'success');
        };
        row.append(openBtn, delBtn);
        list.appendChild(row);
      });
    } catch { /* ignore */ }
  }

  async function exportPptx() {
    const deck = ST.pptDeck;
    if (!deck || !deck.slides.length) return;
    if (typeof window.PptxGenJS !== 'function') {
      toast('PptxGenJS library failed to load. Please check your internet connection and refresh.', 'error');
      return;
    }
    const pptx = new window.PptxGenJS();
    pptx.layout = 'LAYOUT_16x9';
    pptx.title = deck.title || 'PANDAOX Presentation';
    pptx.author = (S.user && S.user.name) || 'PANDAOX AI';

    const th = PPT_THEMES[deck.theme] || PPT_THEMES.midnight;
    const font = deck.font || 'Calibri';

    deck.slides.forEach((sl, idx) => {
      const slide = pptx.addSlide();
      slide.background = { color: th.bg };

      // Top subtle accent bar
      slide.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: 10, h: 0.1, fill: { color: th.accent } });

      if (sl.layout === 'title') {
        slide.addText('PANDAOX PRESENTATION', { x: 0.7, y: 1.2, w: 8.6, h: 0.4, fontSize: 12, bold: true, color: th.accent, fontFace: font });
        slide.addText(sl.title || deck.title, { x: 0.7, y: 1.75, w: sl.image_url ? 5.5 : 8.6, h: 1.6, fontSize: 34, bold: true, color: th.text, fontFace: font, valign: 'top' });
        if (sl.highlight || deck.subtitle) {
          slide.addText(sl.highlight || deck.subtitle, { x: 0.7, y: 3.55, w: sl.image_url ? 5.5 : 8.6, h: 0.8, fontSize: 16, color: th.sub, fontFace: font });
        }
        if (sl.image_url) {
          try { slide.addImage({ data: sl.image_url, x: 6.45, y: 1.35, w: 3.0, h: 3.0 }); } catch { /* ignore */ }
        }
      } else if (sl.layout === 'two_col') {
        slide.addText(sl.title, { x: 0.6, y: 0.45, w: 8.8, h: 0.7, fontSize: 24, bold: true, color: th.accent, fontFace: font });
        const leftItems = (sl.left_col && sl.left_col.length ? sl.left_col : (sl.bullets || []).slice(0, 3)).map(t => ({ text: t, options: { bullet: true, breakLine: true } }));
        const rightItems = (sl.right_col && sl.right_col.length ? sl.right_col : (sl.bullets || []).slice(3)).map(t => ({ text: t, options: { bullet: true, breakLine: true } }));
        if (leftItems.length) slide.addText(leftItems, { x: 0.6, y: 1.3, w: 4.15, h: 3.2, fontSize: 15, color: th.text, fontFace: font, valign: 'top', lineSpacingMultiple: 1.25 });
        if (rightItems.length) slide.addText(rightItems, { x: 5.15, y: 1.3, w: 4.25, h: 3.2, fontSize: 15, color: th.text, fontFace: font, valign: 'top', lineSpacingMultiple: 1.25 });
        if (sl.highlight) {
          slide.addShape(pptx.ShapeType.roundRect, { x: 0.6, y: 4.55, w: 8.8, h: 0.65, fill: { color: th.card }, line: { color: th.accent, width: 1 } });
          slide.addText(sl.highlight, { x: 0.85, y: 4.62, w: 8.3, h: 0.5, fontSize: 13, bold: true, color: th.text, fontFace: font });
        }
      } else {
        slide.addText(sl.title, { x: 0.6, y: 0.45, w: 8.8, h: 0.7, fontSize: 24, bold: true, color: th.accent, fontFace: font });
        const bItems = (sl.bullets || []).map(t => ({ text: t, options: { bullet: true, breakLine: true } }));
        if (bItems.length) {
          slide.addText(bItems, { x: 0.6, y: 1.3, w: sl.image_url ? 5.2 : 8.8, h: 3.1, fontSize: 16, color: th.text, fontFace: font, valign: 'top', lineSpacingMultiple: 1.3 });
        }
        if (sl.highlight) {
          slide.addShape(pptx.ShapeType.roundRect, { x: 0.6, y: 4.5, w: sl.image_url ? 5.2 : 8.8, h: 0.65, fill: { color: th.card }, line: { color: th.accent, width: 1 } });
          slide.addText(sl.highlight, { x: 0.85, y: 4.58, w: sl.image_url ? 4.7 : 8.3, h: 0.48, fontSize: 13, bold: true, color: th.text, fontFace: font });
        }
        if (sl.image_url) {
          try { slide.addImage({ data: sl.image_url, x: 6.1, y: 1.35, w: 3.3, h: 3.3 }); } catch { /* ignore */ }
        }
      }
      slide.addText(`${idx + 1} / ${deck.slides.length}`, { x: 8.6, y: 5.22, w: 1.0, h: 0.25, fontSize: 10, color: th.sub, align: 'right', fontFace: font });
      if (sl.notes) slide.addNotes(sl.notes);
    });

    const fname = (deck.title || 'PANDAOX-Presentation').replace(/[^a-zA-Z0-9_\- ]+/g, '').trim().replace(/\s+/g, '_') || 'PANDAOX_Presentation';
    await pptx.writeFile({ fileName: `${fname}.pptx` });
    toast(`Downloaded ${fname}.pptx!`, 'success');
  }

  function wirePptEvents() {
    if (!$('pptGenerateBtn')) return;
    $('pptSlideCount').oninput = () => { $('pptCountLabel').textContent = $('pptSlideCount').value; };
    $('pptTheme').onchange = () => { if (ST.pptDeck) { ST.pptDeck.theme = $('pptTheme').value; renderPptWorkspace(); } };
    $('pptFont').onchange = () => { if (ST.pptDeck) { ST.pptDeck.font = $('pptFont').value; renderPptWorkspace(); } };
    ['peTitle', 'peLayout', 'peBullets', 'peLeftCol', 'peRightCol', 'peHighlight', 'peNotes', 'peImgPrompt'].forEach(id => {
      $(id).addEventListener('input', syncEditorToCurrentSlide);
      $(id).addEventListener('change', syncEditorToCurrentSlide);
    });

    $('pptGenerateBtn').onclick = async () => {
      const btn = $('pptGenerateBtn');
      const prompt = $('pptPrompt').value.trim();
      const file = $('pptFileInput').files[0];
      const refFile = $('pptRefFileInput') ? $('pptRefFileInput').files[0] : null;
      if (!prompt && !file) return toast('Enter a topic/prompt or upload a PDF/DOCX file.', 'error');
      if (!validateStudioFile(file) || !validateStudioFile(refFile)) return;
      btn.disabled = true;
      btn.textContent = 'Generating slides…';
      try {
        const payload = {
          prompt,
          title: $('pptTitleInput').value.trim(),
          slide_count: Number($('pptSlideCount').value || 8),
          theme: $('pptTheme').value,
          font: $('pptFont').value,
          layout: $('pptLayoutPref').value,
          include_images: $('pptIncludeImages').checked,
        };
        if (file) {
          payload.file_name = file.name;
          payload.file_data = await readFileAsBase64(file);
        }
        if (refFile) {
          payload.ref_file_name = refFile.name;
          payload.ref_file_data = await readFileAsBase64(refFile);
        }
        const d = await api('/api/studio/ppt/generate', 'POST', payload);
        ST.pptDeck = d.presentation;
        ST.pptIndex = 0;
        renderPptWorkspace();
        loadSavedPresentations();
        refreshStudioQuotas();
        toast(`Generated ${d.presentation.slides.length}-slide presentation!`, 'success');
      } catch (err) {
        toast(err.message, 'error');
        refreshStudioQuotas();
      } finally {
        btn.disabled = false;
        btn.textContent = 'Generate Presentation';
        refreshStudioQuotas();
      }
    };

    $('pptAddSlideBtn').onclick = () => {
      if (!ST.pptDeck) return;
      ST.pptDeck.slides.push({
        id: 's' + Date.now(),
        title: 'New Slide',
        layout: 'bullets',
        bullets: ['Add your first point here', 'Add your second point here'],
        left_col: [], right_col: [], highlight: '', notes: '', image_prompt: '', image_url: '',
      });
      ST.pptIndex = ST.pptDeck.slides.length - 1;
      renderPptWorkspace();
    };

    $('pptDelSlideBtn').onclick = () => {
      if (!ST.pptDeck || ST.pptDeck.slides.length <= 1) return toast('A deck must keep at least 1 slide.', 'info');
      ST.pptDeck.slides.splice(ST.pptIndex, 1);
      ST.pptIndex = Math.max(0, ST.pptIndex - 1);
      renderPptWorkspace();
    };

    $('peGenImgBtn').onclick = async () => {
      if (!ST.pptDeck || !ST.pptDeck.slides[ST.pptIndex]) return;
      const p = $('peImgPrompt').value.trim() || ST.pptDeck.slides[ST.pptIndex].title;
      const btn = $('peGenImgBtn');
      btn.disabled = true;
      btn.textContent = 'Generating…';
      try {
        const d = await api('/api/studio/ppt/image', 'POST', { prompt: p });
        ST.pptDeck.slides[ST.pptIndex].image_url = d.image_url;
        renderPptWorkspace();
        toast('AI image added to slide!', 'success');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Generate Image';
      }
    };

    $('peRemoveImgBtn').onclick = () => {
      if (!ST.pptDeck || !ST.pptDeck.slides[ST.pptIndex]) return;
      ST.pptDeck.slides[ST.pptIndex].image_url = '';
      renderPptWorkspace();
    };

    $('pptSaveBtn').onclick = async () => {
      if (!ST.pptDeck) return;
      try {
        const d = await api(`/api/studio/ppt/${ST.pptDeck.id}`, 'PUT', {
          title: ST.pptDeck.title,
          subtitle: ST.pptDeck.subtitle,
          theme: ST.pptDeck.theme,
          font: ST.pptDeck.font,
          slides: ST.pptDeck.slides,
        });
        ST.pptDeck = d.presentation;
        loadSavedPresentations();
        toast('Presentation saved!', 'success');
      } catch (err) { toast(err.message, 'error'); }
    };

    $('pptDownloadBtn').onclick = exportPptx;

    if ($('pptFormatMathBtn')) {
      $('pptFormatMathBtn').onclick = async () => {
        if (!ST.pptDeck) return toast('Generate or open a presentation first.', 'info');
        const btn = $('pptFormatMathBtn');
        btn.disabled = true;
        try {
          const d = await api('/api/studio/ppt/format-math', 'POST', { slides: ST.pptDeck.slides });
          ST.pptDeck.slides = d.slides;
          renderPptWorkspace();
          toast('Math formulas formatted across all slides!', 'success');
        } catch (err) { toast(err.message, 'error'); }
        finally { btn.disabled = false; }
      };
    }

    // Preview Slideshow Modal
    const updatePreview = () => {
      if (!ST.pptDeck) return;
      const sl = ST.pptDeck.slides[ST.pptPreviewIdx];
      $('pptPrevCounter').textContent = `Slide ${ST.pptPreviewIdx + 1} / ${ST.pptDeck.slides.length}`;
      $('pptPrevStage').innerHTML = '<div class="ppt-canvas" id="pptPrevCanvas"></div>';
      renderSlideCanvas($('pptPrevCanvas'), sl, ST.pptDeck.theme, ST.pptDeck.font, ST.pptDeck.title);
    };
    $('pptPreviewBtn').onclick = () => {
      if (!ST.pptDeck) return;
      ST.pptPreviewIdx = ST.pptIndex;
      updatePreview();
      $('pptPreviewModal').hidden = false;
    };
    $('pptPrevSlideBtn').onclick = () => { if (ST.pptDeck) { ST.pptPreviewIdx = Math.max(0, ST.pptPreviewIdx - 1); updatePreview(); } };
    $('pptNextSlideBtn').onclick = () => { if (ST.pptDeck) { ST.pptPreviewIdx = Math.min(ST.pptDeck.slides.length - 1, ST.pptPreviewIdx + 1); updatePreview(); } };
    $('pptClosePrevBtn').onclick = () => { $('pptPreviewModal').hidden = true; };
  }

  /* =========================================================
   * MODULE 2: AI GOOGLE DOCS MAKER
   * ========================================================= */
  async function loadSavedDocs() {
    try {
      const d = await api('/api/studio/docs');
      const list = $('docsSavedList');
      list.innerHTML = '';
      if (!(d.documents || []).length) {
        list.innerHTML = '<div class="muted small">No saved documents yet.</div>';
        return;
      }
      d.documents.forEach(doc => {
        const row = document.createElement('div');
        row.className = 'saved-mini-item';
        const openBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'link-title', textContent: doc.title });
        openBtn.onclick = () => {
          ST.docId = doc.id;
          $('docsTitle').value = doc.title || '';
          $('docsType').value = doc.doc_type || 'custom';
          $('docsEditor').innerHTML = doc.content_html || '';
          $('docsMargin').value = doc.margin || 'normal';
          $('docsFont').value = doc.font || 'Calibri';
          $('docsHeader').value = doc.header_text || '';
          $('docsFooter').value = doc.footer_text || '';
          $('docsPageNums').checked = doc.page_numbers !== false;
        };
        const delBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'btn sm danger-outline', textContent: '✕' });
        delBtn.onclick = async () => {
          const ok = await confirmModal({ title: 'Delete document?', message: `Delete "${doc.title}"?`, confirmText: 'Delete', danger: true });
          if (!ok) return;
          await api(`/api/studio/docs/${doc.id}`, 'DELETE');
          if (ST.docId === doc.id) ST.docId = null;
          loadSavedDocs();
          toast('Document deleted.', 'success');
        };
        row.append(openBtn, delBtn);
        list.appendChild(row);
      });
    } catch { /* ignore */ }
  }

  async function exportCurrentDoc(fmt) {
    const title = $('docsTitle').value.trim() || 'PANDAOX Document';
    const payload = {
      format: fmt,
      title,
      content_html: $('docsEditor').innerHTML,
      margin: $('docsMargin').value,
      header_text: $('docsHeader').value.trim(),
      footer_text: $('docsFooter').value.trim(),
      page_numbers: $('docsPageNums').checked,
      font: $('docsFont').value,
    };
    const res = await fetch(API_BASE + '/api/studio/docs/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || 'Export failed.');
    }
    const blob = await res.blob();
    const safe = title.replace(/[^a-zA-Z0-9_\- ]+/g, '').trim().replace(/\s+/g, '_') || 'PANDAOX_Document';
    downloadBlob(blob, `${safe}.${fmt}`);
    toast(`Exported ${safe}.${fmt}!`, 'success');
  }

  function wireDocsEvents() {
    if (!$('docsGenerateBtn')) return;
    $('docsGenerateBtn').onclick = async () => {
      const btn = $('docsGenerateBtn');
      const title = $('docsTitle').value.trim();
      const prompt = $('docsPrompt').value.trim();
      const refFile = $('docsRefFileInput') ? $('docsRefFileInput').files[0] : null;
      if (!prompt && !title && !refFile) return toast('Enter a topic, document title, or upload a reference DOCX/PDF.', 'error');
      if (!validateStudioFile(refFile)) return;
      btn.disabled = true;
      btn.textContent = 'Generating…';
      try {
        const payload = {
          doc_type: $('docsType').value,
          title,
          prompt,
          margin: $('docsMargin').value,
          header_text: $('docsHeader').value.trim(),
          footer_text: $('docsFooter').value.trim(),
          page_numbers: $('docsPageNums').checked,
          font: $('docsFont').value,
        };
        if (refFile) {
          payload.ref_file_name = refFile.name;
          payload.ref_file_data = await readFileAsBase64(refFile);
        }
        const d = await api('/api/studio/docs/generate', 'POST', payload);
        ST.docId = d.document.id;
        $('docsTitle').value = d.document.title;
        $('docsEditor').innerHTML = d.document.content_html;
        loadSavedDocs();
        refreshStudioQuotas();
        toast('Document generated!', 'success');
      } catch (err) { toast(err.message, 'error'); refreshStudioQuotas(); }
      finally { btn.disabled = false; btn.textContent = 'Generate Document'; refreshStudioQuotas(); }
    };

    document.querySelectorAll('.tb-btn[data-cmd]').forEach(b => {
      b.onclick = () => { $('docsEditor').focus(); document.execCommand(b.dataset.cmd, false, null); };
    });
    document.querySelectorAll('.tb-btn[data-block]').forEach(b => {
      b.onclick = () => { $('docsEditor').focus(); document.execCommand('formatBlock', false, b.dataset.block); };
    });

    $('docsInsertTableBtn').onclick = () => {
      $('docsEditor').focus();
      const html = '<table><tr><th>Heading 1</th><th>Heading 2</th><th>Heading 3</th></tr><tr><td>Row 1</td><td>Value</td><td>Notes</td></tr><tr><td>Row 2</td><td>Value</td><td>Notes</td></tr></table><p></p>';
      document.execCommand('insertHTML', false, html);
    };
    $('docsPageBreakBtn').onclick = () => {
      $('docsEditor').focus();
      document.execCommand('insertHTML', false, '<div class="page-break" contenteditable="false">— Page Break —</div><p></p>');
    };
    $('docsInsertImgBtn').onclick = () => $('docsImgFile').click();
    $('docsImgFile').onchange = async () => {
      const f = $('docsImgFile').files[0];
      if (!f) return;
      const uri = await readFileAsBase64(f);
      $('docsEditor').focus();
      document.execCommand('insertHTML', false, `<p><img src="${uri}" alt="Inserted image"></p>`);
      $('docsImgFile').value = '';
    };

    document.querySelectorAll('[data-ai-doc]').forEach(btn => {
      btn.onclick = async () => {
        const action = btn.dataset.aiDoc;
        const sel = window.getSelection();
        const selText = (sel && sel.toString().trim() && $('docsEditor').contains(sel.anchorNode)) ? sel.toString().trim() : '';
        const text = selText || $('docsEditor').innerText.trim();
        if (!text) return toast('Write or generate content first.', 'info');
        btn.disabled = true;
        const orig = btn.textContent;
        btn.textContent = 'Working…';
        try {
          const d = await api('/api/studio/docs/ai-action', 'POST', { action, text });
          if (selText) {
            $('docsEditor').focus();
            document.execCommand('insertHTML', false, d.html);
          } else {
            $('docsEditor').innerHTML = d.html;
          }
          toast(`Applied AI ${action}!`, 'success');
        } catch (err) { toast(err.message, 'error'); }
        finally { btn.disabled = false; btn.textContent = orig; }
      };
    });

    $('docsSaveBtn').onclick = async () => {
      const title = $('docsTitle').value.trim() || 'Untitled Document';
      const payload = {
        title,
        doc_type: $('docsType').value,
        content_html: $('docsEditor').innerHTML,
        margin: $('docsMargin').value,
        header_text: $('docsHeader').value.trim(),
        footer_text: $('docsFooter').value.trim(),
        page_numbers: $('docsPageNums').checked,
        font: $('docsFont').value,
      };
      try {
        if (ST.docId) {
          await api(`/api/studio/docs/${ST.docId}`, 'PUT', payload);
        } else {
          const d = await api('/api/studio/docs/generate', 'POST', { ...payload, prompt: $('docsEditor').innerText.slice(0, 200) || title });
          ST.docId = d.document.id;
        }
        loadSavedDocs();
        toast('Document saved!', 'success');
      } catch (err) { toast(err.message, 'error'); }
    };

    if ($('docsFormatMathBtn')) {
      $('docsFormatMathBtn').onclick = async () => {
        const btn = $('docsFormatMathBtn');
        btn.disabled = true;
        try {
          const d = await api('/api/studio/docs/format-math', 'POST', { content_html: $('docsEditor').innerHTML });
          $('docsEditor').innerHTML = d.html;
          toast('Math formulas formatted!', 'success');
        } catch (err) {
          toast(err.message, 'error');
        } finally {
          btn.disabled = false;
        }
      };
    }

    $('docsExpDocxBtn').onclick = () => exportCurrentDoc('docx').catch(e => toast(e.message, 'error'));
    $('docsExpPdfBtn').onclick = () => exportCurrentDoc('pdf').catch(e => toast(e.message, 'error'));
    $('docsExpTxtBtn').onclick = () => exportCurrentDoc('txt').catch(e => toast(e.message, 'error'));
  }

  /* =========================================================
   * MODULE 3: Q&A -> DOCX/PDF CONVERSION (PLAN-BASED & ADMIN-CONTROLLED)
   * ========================================================= */
  function collectQaItems(scope, targetMsgEl) {
    const msgs = Array.from(document.querySelectorAll('#messages article.msg'));
    if (scope === 'single' && targetMsgEl) {
      const idx = msgs.indexOf(targetMsgEl);
      let q = '';
      for (let i = idx - 1; i >= 0; i--) {
        if (msgs[i].dataset.role === 'user') { q = msgs[i].dataset.rawText || ''; break; }
      }
      return [{ question: q || 'Question', answer: targetMsgEl.dataset.rawText || '' }];
    }
    const items = [];
    let lastQ = '';
    msgs.forEach(m => {
      if (m.dataset.role === 'user') {
        lastQ = m.dataset.rawText || '';
      } else if (m.dataset.role === 'assistant' && m.dataset.rawText) {
        items.push({ question: lastQ || 'Study Note', answer: m.dataset.rawText });
        lastQ = '';
      }
    });
    return items;
  }

  async function refreshQaQuotaUI() {
    const banner = $('qaQuotaBanner');
    const dlBtn = $('qaDownloadBtn');
    try {
      const st = await api('/api/studio/qa-convert/status');
      ST.qaStatus = st;
      if (!st.enabled) {
        banner.className = 'quota-banner warn';
        banner.textContent = st.reason || 'Convert to Document is disabled on your plan.';
        dlBtn.disabled = true;
      } else if (st.is_unlimited) {
        banner.className = 'quota-banner ok';
        banner.textContent = `Plan: ${st.plan_name} · ∞ Unlimited document conversions (${st.used} created so far)`;
        dlBtn.disabled = false;
      } else if (st.can_convert) {
        banner.className = 'quota-banner ok';
        banner.textContent = `Plan: ${st.plan_name} · ${st.remaining} of ${st.limit} conversions remaining`;
        dlBtn.disabled = false;
      } else {
        banner.className = 'quota-banner warn';
        banner.textContent = st.reason || `Conversion limit reached (${st.used} / ${st.limit}).`;
        dlBtn.disabled = true;
      }
    } catch (err) {
      banner.className = 'quota-banner warn';
      banner.textContent = err.message || 'Could not check conversion quota.';
      dlBtn.disabled = true;
    }
  }

  window.openQaConvertModal = async function (msgEl = null) {
    ST.qaSelectedEl = msgEl;
    $('qaScope').value = msgEl ? 'single' : 'all';
    const chatTitle = ($('chatTitle') && $('chatTitle').textContent) || 'PANDAOX Study Notes';
    $('qaDocTitle').value = chatTitle === 'New chat' ? 'PANDAOX Study Notes' : chatTitle;
    $('qaConvertModal').hidden = false;
    await refreshQaQuotaUI();
  };

  function wireQaConvertEvents() {
    if ($('convertChatQaBtn')) $('convertChatQaBtn').onclick = () => window.openQaConvertModal(null);
    if ($('qaCancelBtn')) $('qaCancelBtn').onclick = () => { $('qaConvertModal').hidden = true; };
    if ($('qaConvertModal')) {
      $('qaConvertModal').onclick = e => { if (e.target === $('qaConvertModal')) $('qaConvertModal').hidden = true; };
    }
    if ($('qaDownloadBtn')) {
      $('qaDownloadBtn').onclick = async () => {
        const items = collectQaItems($('qaScope').value, ST.qaSelectedEl);
        if (!items.length) return toast('No Q&A content found to convert.', 'info');
        const fmt = $('qaFormat').value;
        const title = $('qaDocTitle').value.trim() || 'PANDAOX Study Notes';
        const btn = $('qaDownloadBtn');
        btn.disabled = true;
        btn.textContent = 'Converting…';
        try {
          const res = await fetch(API_BASE + '/api/studio/qa-convert', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token },
            body: JSON.stringify({
              title,
              format: fmt,
              items,
              header_text: $('qaHeader').value.trim(),
              footer_text: $('qaFooter').value.trim(),
              page_numbers: $('qaPageNums').checked,
            }),
          });
          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.error || `Conversion failed (${res.status})`);
          }
          const blob = await res.blob();
          const safe = title.replace(/[^a-zA-Z0-9_\- ]+/g, '').trim().replace(/\s+/g, '_') || 'PANDAOX_Study_Notes';
          downloadBlob(blob, `${safe}.${fmt}`);
          toast(`Downloaded ${safe}.${fmt}!`, 'success');
          await refreshQaQuotaUI();
        } catch (err) {
          toast(err.message, 'error');
          await refreshQaQuotaUI();
        } finally {
          btn.textContent = 'Download Document';
        }
      };
    }
  }

  /* =========================================================
   * STUDIO QUOTAS & VIEW INITIALIZERS
   * ========================================================= */
  function applyQuotaBadge(badgeId, btnId, q, label, lockIds = {}) {
    const badge = $(badgeId);
    const btn = $(btnId);
    const navLock = lockIds.nav ? $(lockIds.nav) : null;
    const banner = lockIds.banner ? $(lockIds.banner) : null;
    const lockMsg = lockIds.msg ? $(lockIds.msg) : null;
    if (!q) return;
    const isLocked = !q.enabled || !q.can_use;
    if (navLock) navLock.hidden = !isLocked;
    if (banner) {
      banner.hidden = !isLocked;
      if (isLocked && lockMsg) {
        lockMsg.textContent = q.reason || `${label} is locked on your current plan. Upgrade to a paid plan or contact admin to unlock it.`;
      }
    }
    if (!badge) return;
    if (!q.enabled || q.limit === 0) {
      badge.className = 'pill bad';
      badge.textContent = q.requires_plan ? `🔒 Locked (Paid Plan)` : `${label}: Off`;
      if (btn) btn.disabled = true;
    } else if (q.is_unlimited) {
      badge.className = 'pill good';
      badge.textContent = `∞ Unlimited (${q.used} used${q.daily ? ' today' : ''})`;
      if (btn) btn.disabled = false;
    } else if (q.can_use) {
      badge.className = 'pill good';
      badge.textContent = `${q.remaining} / ${q.limit} left${q.daily ? ' today' : ''}`;
      if (btn) btn.disabled = false;
    } else {
      badge.className = 'pill bad';
      badge.textContent = `🔒 ${q.daily ? 'Daily ' : ''}Limit reached (${q.used}/${q.limit})`;
      if (btn) btn.disabled = true;
    }
  }

  async function refreshStudioQuotas() {
    if (!S.token) return;
    try {
      const q = await api('/api/studio/quotas');
      applyQuotaBadge('pptQuotaBadge', 'pptGenerateBtn', q.ppt, 'PPT');
      applyQuotaBadge('docsQuotaBadge', 'docsGenerateBtn', q.docs, 'Docs');
      if (q.mindmap) applyQuotaBadge('mmQuotaBadge', 'mmGenerateBtn', q.mindmap, 'MindMap', { nav: 'navMindmapLock', banner: 'mmLockBanner', msg: 'mmLockMsg' });
      if (q.qpaper) applyQuotaBadge('qpQuotaBadge', 'qpGenerateBtn', q.qpaper, 'QPaper', { nav: 'navQpaperLock', banner: 'qpLockBanner', msg: 'qpLockMsg' });
      if (q.career) {
        applyQuotaBadge('careerQuotaBadge', 'cAnalyzeBtn', q.career, 'Career');
        if ($('cAiPlanBtn')) $('cAiPlanBtn').disabled = !q.career.enabled || !q.career.can_use;
      }
    } catch { /* ignore */ }
  }
  window.refreshStudioQuotas = refreshStudioQuotas;

  window.initPptView = async () => {
    await ensureStudioStatus();
    refreshStudioQuotas();
    loadSavedPresentations();
  };

  window.initDocsView = async () => {
    const st = await ensureStudioStatus();
    if ($('docsDriveBtn')) {
      $('docsDriveBtn').disabled = !st.google_drive_enabled;
      $('docsDriveBtn').textContent = st.google_drive_enabled ? 'Save to Drive' : 'Drive Save (Off)';
    }
    refreshStudioQuotas();
    loadSavedDocs();
  };

  /* =========================================================
   * MODULE 4: AI MIND MAP & DIAGRAM MAKER (Interactive SVG)
   * ========================================================= */
  const MM = {
    diagram: null,
    selId: null,
    zoom: 1,
    panX: 0,
    panY: 0,
    dragNode: null,
    panDrag: null,
  };

  function svgEl(tag, attrs = {}) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
    return el;
  }

  function renderMindmapCanvas() {
    const svg = $('mmSvg');
    if (!svg) return;
    const d = MM.diagram;
    const has = !!(d && Array.isArray(d.nodes) && d.nodes.length);
    ['mmSaveBtn', 'mmExpPngBtn', 'mmExpSvgBtn', 'mmExpPdfBtn'].forEach(id => {
      if ($(id)) $(id).disabled = !has;
    });
    if ($('mmTitleLabel')) $('mmTitleLabel').textContent = has ? `${d.title} (${d.nodes.length} nodes)` : 'Interactive Diagram Canvas';
    if ($('mmZoomLabel')) $('mmZoomLabel').textContent = `${Math.round(MM.zoom * 100)}%`;

    if (!has) {
      svg.innerHTML = '<text x="540" y="340" text-anchor="middle" fill="#64748b" font-size="16" font-family="Instrument Sans, sans-serif">Enter a topic or upload study notes on the left to generate an interactive diagram.</text>';
      return;
    }

    svg.innerHTML = '';
    const defs = svgEl('defs');
    const marker = svgEl('marker', { id: 'mmArrow', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' });
    marker.appendChild(svgEl('path', { d: 'M 0 1 L 10 5 L 0 9 z', fill: '#64748b' }));
    defs.appendChild(marker);
    svg.appendChild(defs);

    const rootG = svgEl('g', { transform: `translate(${MM.panX}, ${MM.panY}) scale(${MM.zoom})` });
    const nodeMap = Object.fromEntries(d.nodes.map(n => [n.id, n]));

    // Draw edges first
    (d.edges || []).forEach(ed => {
      const a = nodeMap[ed.from];
      const b = nodeMap[ed.to];
      if (!a || !b) return;
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2 - 18;
      const path = svgEl('path', {
        d: `M ${a.x} ${a.y} Q ${mx} ${my} ${b.x} ${b.y}`,
        fill: 'none',
        stroke: b.color || '#64748b',
        'stroke-width': 2.2,
        'stroke-opacity': 0.72,
        'marker-end': 'url(#mmArrow)',
      });
      rootG.appendChild(path);
      if (ed.label) {
        const lbl = svgEl('text', {
          x: (a.x + b.x) / 2,
          y: (a.y + b.y) / 2 - 12,
          'text-anchor': 'middle',
          fill: '#334155',
          'font-size': 11,
          'font-family': 'Instrument Sans, sans-serif',
        });
        lbl.textContent = ed.label;
        rootG.appendChild(lbl);
      }
    });

    // Draw nodes
    d.nodes.forEach(n => {
      const g = svgEl('g', { class: 'mm-node-g' + (MM.selId === n.id ? ' selected' : ''), 'data-nid': n.id });
      const label = String(n.label || '');
      const w = Math.max(120, Math.min(240, label.length * 8 + 36));
      const h = n.level === 0 ? 50 : 42;
      const fill = n.color || '#4f46e5';

      if (n.shape === 'diamond') {
        const pts = `${n.x},${n.y - h / 1.3} ${n.x + w / 1.7},${n.y} ${n.x},${n.y + h / 1.3} ${n.x - w / 1.7},${n.y}`;
        g.appendChild(svgEl('polygon', { points: pts, fill, stroke: '#fff', 'stroke-width': 2 }));
      } else {
        const rx = n.shape === 'pill' ? h / 2 : 10;
        g.appendChild(svgEl('rect', { x: n.x - w / 2, y: n.y - h / 2, width: w, height: h, rx, fill, stroke: '#fff', 'stroke-width': 2 }));
      }

      const txt = svgEl('text', {
        x: n.x,
        y: n.y + 4,
        'text-anchor': 'middle',
        fill: '#ffffff',
        'font-size': n.level === 0 ? 13.5 : 12.5,
        'font-weight': n.level === 0 ? '700' : '600',
        'font-family': 'Instrument Sans, sans-serif',
      });
      txt.textContent = label.length > 26 ? label.slice(0, 24) + '…' : label;
      g.appendChild(txt);
      if (n.details) {
        const titleEl = svgEl('title');
        titleEl.textContent = `${label}: ${n.details}`;
        g.appendChild(titleEl);
      }

      g.addEventListener('pointerdown', e => {
        e.stopPropagation();
        MM.selId = n.id;
        syncMmNodeEditor();
        renderMindmapCanvas();
        const pt = svg.getBoundingClientRect();
        const scaleX = 1080 / Math.max(1, pt.width);
        const scaleY = 680 / Math.max(1, pt.height);
        MM.dragNode = {
          node: n,
          startX: e.clientX,
          startY: e.clientY,
          origX: n.x,
          origY: n.y,
          scaleX: scaleX / MM.zoom,
          scaleY: scaleY / MM.zoom,
        };
      });

      rootG.appendChild(g);
    });

    svg.appendChild(rootG);
  }

  function syncMmNodeEditor() {
    const d = MM.diagram;
    const node = d && (d.nodes || []).find(n => n.id === MM.selId);
    if (!node) {
      $('mmNoSelHint').hidden = false;
      $('mmSelFields').hidden = true;
      return;
    }
    $('mmNoSelHint').hidden = true;
    $('mmSelFields').hidden = false;
    $('mmNodeLabel').value = node.label || '';
    $('mmNodeDetails').value = node.details || '';
    $('mmNodeColor').value = /^#[0-9a-fA-F]{6}$/.test(node.color || '') ? node.color : '#4f46e5';
    $('mmNodeShape').value = node.shape || 'rect';
  }

  function buildCleanSvgString() {
    const svg = $('mmSvg').cloneNode(true);
    svg.setAttribute('width', '1080');
    svg.setAttribute('height', '680');
    const bg = svgEl('rect', { x: 0, y: 0, width: 1080, height: 680, fill: '#f8fafc' });
    svg.insertBefore(bg, svg.firstChild);
    return new XMLSerializer().serializeToString(svg);
  }

  function svgToPngDataUrl(svgStr) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      const blob = new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      img.onload = () => {
        const canvas = document.createElement('canvas');
        canvas.width = 1620;
        canvas.height = 1020;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#f8fafc';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        resolve(canvas.toDataURL('image/png'));
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Could not rasterize diagram.')); };
      img.src = url;
    });
  }

  async function loadSavedMindmaps() {
    try {
      const d = await api('/api/studio/mindmap');
      const list = $('mmSavedList');
      list.innerHTML = '';
      if (!(d.diagrams || []).length) {
        list.innerHTML = '<div class="muted small">No saved diagrams yet.</div>';
        return;
      }
      d.diagrams.forEach(item => {
        const row = document.createElement('div');
        row.className = 'saved-mini-item';
        const openBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'link-title', textContent: `${item.title} (${item.diagram_type})` });
        openBtn.onclick = () => { MM.diagram = item; MM.selId = null; MM.zoom = 1; MM.panX = 0; MM.panY = 0; syncMmNodeEditor(); renderMindmapCanvas(); };
        const delBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'btn sm danger-outline', textContent: '✕' });
        delBtn.onclick = async () => {
          await api(`/api/studio/mindmap/${item.id}`, 'DELETE');
          if (MM.diagram && MM.diagram.id === item.id) { MM.diagram = null; renderMindmapCanvas(); }
          loadSavedMindmaps();
        };
        row.append(openBtn, delBtn);
        list.appendChild(row);
      });
    } catch { /* ignore */ }
  }

  function wireMindmapEvents() {
    if (!$('mmGenerateBtn')) return;
    const svg = $('mmSvg');
    svg.addEventListener('pointerdown', e => {
      if (!MM.diagram) return;
      MM.panDrag = { x: e.clientX, y: e.clientY, ox: MM.panX, oy: MM.panY };
    });
    window.addEventListener('pointermove', e => {
      if (MM.dragNode) {
        const dn = MM.dragNode;
        dn.node.x = Math.round(dn.origX + (e.clientX - dn.startX) * dn.scaleX);
        dn.node.y = Math.round(dn.origY + (e.clientY - dn.startY) * dn.scaleY);
        renderMindmapCanvas();
      } else if (MM.panDrag) {
        const pt = svg.getBoundingClientRect();
        const sx = 1080 / Math.max(1, pt.width);
        const sy = 680 / Math.max(1, pt.height);
        MM.panX = MM.panDrag.ox + (e.clientX - MM.panDrag.x) * sx;
        MM.panY = MM.panDrag.oy + (e.clientY - MM.panDrag.y) * sy;
        renderMindmapCanvas();
      }
    });
    window.addEventListener('pointerup', () => { MM.dragNode = null; MM.panDrag = null; });

    $('mmZoomInBtn').onclick = () => { MM.zoom = Math.min(2.4, MM.zoom + 0.15); renderMindmapCanvas(); };
    $('mmZoomOutBtn').onclick = () => { MM.zoom = Math.max(0.45, MM.zoom - 0.15); renderMindmapCanvas(); };
    $('mmResetViewBtn').onclick = () => { MM.zoom = 1; MM.panX = 0; MM.panY = 0; renderMindmapCanvas(); };

    const updateSelNode = () => {
      const node = MM.diagram && (MM.diagram.nodes || []).find(n => n.id === MM.selId);
      if (!node) return;
      node.label = $('mmNodeLabel').value;
      node.details = $('mmNodeDetails').value;
      node.color = $('mmNodeColor').value;
      node.shape = $('mmNodeShape').value;
      renderMindmapCanvas();
    };
    ['mmNodeLabel', 'mmNodeDetails', 'mmNodeColor', 'mmNodeShape'].forEach(id => {
      $(id).addEventListener('input', updateSelNode);
      $(id).addEventListener('change', updateSelNode);
    });

    $('mmAddBranchBtn').onclick = () => {
      const parent = MM.diagram && (MM.diagram.nodes || []).find(n => n.id === MM.selId);
      if (!parent) return;
      const nid = 'n' + Date.now();
      const child = {
        id: nid,
        label: 'New Branch',
        level: (parent.level || 0) + 1,
        color: parent.color || '#0891b2',
        shape: 'rect',
        details: '',
        x: parent.x + 150,
        y: parent.y + 80,
      };
      MM.diagram.nodes.push(child);
      MM.diagram.edges.push({ id: 'e' + Date.now(), from: parent.id, to: nid, label: '' });
      MM.selId = nid;
      syncMmNodeEditor();
      renderMindmapCanvas();
    };

    $('mmDelNodeBtn').onclick = () => {
      if (!MM.diagram || !MM.selId) return;
      if (MM.diagram.nodes.length <= 1) return toast('Keep at least 1 node.', 'info');
      MM.diagram.nodes = MM.diagram.nodes.filter(n => n.id !== MM.selId);
      MM.diagram.edges = MM.diagram.edges.filter(e => e.from !== MM.selId && e.to !== MM.selId);
      MM.selId = null;
      syncMmNodeEditor();
      renderMindmapCanvas();
    };

    $('mmGenerateBtn').onclick = async () => {
      const btn = $('mmGenerateBtn');
      const prompt = $('mmPrompt').value.trim();
      const file = $('mmFileInput').files[0];
      if (!prompt && !file) return toast('Enter a topic, notes, or upload study material.', 'error');
      btn.disabled = true;
      btn.textContent = 'Generating diagram…';
      try {
        const payload = { prompt, diagram_type: $('mmType').value };
        if (file) {
          payload.file_name = file.name;
          payload.file_data = await readFileAsBase64(file);
        }
        const d = await api('/api/studio/mindmap/generate', 'POST', payload);
        MM.diagram = d.diagram;
        MM.selId = null;
        MM.zoom = 1; MM.panX = 0; MM.panY = 0;
        syncMmNodeEditor();
        renderMindmapCanvas();
        loadSavedMindmaps();
        refreshStudioQuotas();
        toast(`Generated ${d.diagram.nodes.length}-node diagram!`, 'success');
      } catch (err) { toast(err.message, 'error'); refreshStudioQuotas(); }
      finally { btn.disabled = false; btn.textContent = 'Generate Diagram'; refreshStudioQuotas(); }
    };

    $('mmSaveBtn').onclick = async () => {
      if (!MM.diagram) return;
      try {
        const d = await api(`/api/studio/mindmap/${MM.diagram.id}`, 'PUT', {
          title: MM.diagram.title,
          diagram_type: MM.diagram.diagram_type,
          nodes: MM.diagram.nodes,
          edges: MM.diagram.edges,
        });
        MM.diagram = d.diagram;
        loadSavedMindmaps();
        toast('Diagram saved!', 'success');
      } catch (err) { toast(err.message, 'error'); }
    };

    $('mmExpSvgBtn').onclick = () => {
      if (!MM.diagram) return;
      const svgStr = buildCleanSvgString();
      downloadBlob(new Blob([svgStr], { type: 'image/svg+xml;charset=utf-8' }), `${(MM.diagram.title || 'Diagram').replace(/\s+/g, '_')}.svg`);
    };
    $('mmExpPngBtn').onclick = async () => {
      if (!MM.diagram) return;
      try {
        const pngUrl = await svgToPngDataUrl(buildCleanSvgString());
        const a = document.createElement('a');
        a.href = pngUrl;
        a.download = `${(MM.diagram.title || 'Diagram').replace(/\s+/g, '_')}.png`;
        document.body.appendChild(a);
        a.click();
        a.remove();
      } catch (err) { toast(err.message, 'error'); }
    };
    $('mmExpPdfBtn').onclick = async () => {
      if (!MM.diagram) return;
      try {
        const pngUrl = await svgToPngDataUrl(buildCleanSvgString());
        const res = await fetch(API_BASE + '/api/studio/mindmap/export-pdf', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token },
          body: JSON.stringify({ title: MM.diagram.title, png_data: pngUrl, nodes: MM.diagram.nodes }),
        });
        if (!res.ok) throw new Error('PDF export failed.');
        downloadBlob(await res.blob(), `${(MM.diagram.title || 'Diagram').replace(/\s+/g, '_')}.pdf`);
      } catch (err) { toast(err.message, 'error'); }
    };
  }

  /* =========================================================
   * MODULE 5: AI QUESTION PAPER GENERATOR
   * ========================================================= */
  const QP = { paper: null, setIdx: 0, showAns: false };

  function renderQpaperBody() {
    const p = QP.paper;
    const has = !!(p && Array.isArray(p.sets) && p.sets.length);
    ['qpSaveBtn', 'qpExpPdfBtn', 'qpExpDocxBtn'].forEach(id => { if ($(id)) $(id).disabled = !has; });
    if ($('qpToggleAnswersBtn')) $('qpToggleAnswersBtn').hidden = !has;
    if (!has) return;

    if (QP.setIdx >= p.sets.length) QP.setIdx = 0;
    const tabs = $('qpSetTabs');
    tabs.innerHTML = '';
    p.sets.forEach((st, idx) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn sm ' + (idx === QP.setIdx ? 'primary' : '');
      b.textContent = st.set_name || `Set ${String.fromCharCode(65 + idx)}`;
      b.onclick = () => { QP.setIdx = idx; renderQpaperBody(); };
      tabs.appendChild(b);
    });

    const curSet = p.sets[QP.setIdx];
    const body = $('qpPaperBody');
    body.innerHTML = '';
    const hdr = document.createElement('div');
    hdr.className = 'quota-banner ok';
    hdr.textContent = `${p.subject} · ${curSet.set_name || 'Set A'} · ${p.total_marks} Marks · ${p.duration} · ${p.difficulty}`;
    body.appendChild(hdr);

    let qNum = 1;
    (curSet.sections || []).forEach((sec, sIdx) => {
      const secEl = document.createElement('div');
      secEl.className = 'qp-section';
      secEl.innerHTML = `<h4>${esc(sec.title || `Section ${sIdx + 1}`)}</h4>${sec.section_instruction ? `<div class="muted small" style="margin-top:-.35rem">${esc(sec.section_instruction)}</div>` : ''}`;

      (sec.questions || []).forEach((q, qIdx) => {
        const myNum = qNum++;
        const card = document.createElement('div');
        card.className = 'qp-q-card';
        card.innerHTML = `
          <div class="qp-q-head">
            <span class="pill">Q${myNum} · ${esc(String(q.type || 'short').toUpperCase())}</span>
            <div class="btn-row">
              <span class="pill accent">${q.marks || 1} Marks</span>
              <button type="button" class="btn sm qp-regen-btn">Regenerate</button>
            </div>
          </div>
          <div class="qp-q-text" contenteditable="true">${esc(q.question || '')}</div>
          ${(q.options || []).length ? `<ul class="qp-opts">${q.options.map(o => `<li>${esc(o)}</li>`).join('')}</ul>` : ''}
          <div class="qp-ans-box" ${QP.showAns ? '' : 'hidden'}>
            <div><strong>Answer:</strong> ${esc(q.answer || '')}</div>
            ${q.solution ? `<div style="margin-top:.25rem"><strong>Solution:</strong> ${esc(q.solution)}</div>` : ''}
          </div>
        `;
        card.querySelector('.qp-q-text').addEventListener('input', e => {
          q.question = e.target.innerText;
        });
        card.querySelector('.qp-regen-btn').onclick = async btnEv => {
          const rb = btnEv.target;
          rb.disabled = true;
          rb.textContent = '…';
          try {
            const d = await api('/api/studio/qpaper/regenerate-question', 'POST', {
              subject: p.subject,
              topics: p.topics,
              type: q.type || 'short',
              marks: q.marks || 2,
              difficulty: p.difficulty,
              old_question: q.question,
            });
            Object.assign(q, d.question);
            renderQpaperBody();
            toast(`Q${myNum} regenerated!`, 'success');
          } catch (err) { toast(err.message, 'error'); }
          finally { rb.disabled = false; rb.textContent = 'Regenerate'; }
        };
        secEl.appendChild(card);
      });
      body.appendChild(secEl);
    });
  }

  async function loadSavedQpapers() {
    try {
      const d = await api('/api/studio/qpaper');
      const list = $('qpSavedList');
      list.innerHTML = '';
      if (!(d.papers || []).length) {
        list.innerHTML = '<div class="muted small">No saved papers yet.</div>';
        return;
      }
      d.papers.forEach(p => {
        const row = document.createElement('div');
        row.className = 'saved-mini-item';
        const openBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'link-title', textContent: `${p.subject} (${p.total_marks}M)` });
        openBtn.onclick = () => { QP.paper = p; QP.setIdx = 0; renderQpaperBody(); };
        const delBtn = Object.assign(document.createElement('button'), { type: 'button', className: 'btn sm danger-outline', textContent: '✕' });
        delBtn.onclick = async () => {
          await api(`/api/studio/qpaper/${p.id}`, 'DELETE');
          if (QP.paper && QP.paper.id === p.id) QP.paper = null;
          loadSavedQpapers();
        };
        row.append(openBtn, delBtn);
        list.appendChild(row);
      });
    } catch { /* ignore */ }
  }

  async function exportQpaperFile(fmt) {
    if (!QP.paper) return;
    const p = QP.paper;
    const curSet = p.sets[QP.setIdx];
    const mode = $('qpExportMode').value;
    const res = await fetch(API_BASE + '/api/studio/qpaper/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + S.token },
      body: JSON.stringify({
        format: fmt,
        mode,
        subject: p.subject,
        duration: p.duration,
        total_marks: p.total_marks,
        difficulty: p.difficulty,
        set: curSet,
      }),
    });
    if (!res.ok) throw new Error('Export failed.');
    downloadBlob(await res.blob(), `${(p.subject || 'Exam_Paper').replace(/\s+/g, '_')}_${(curSet.set_name || 'SetA').replace(/\s+/g, '')}.${fmt}`);
    toast(`Exported .${fmt.toUpperCase()}!`, 'success');
  }

  function syncQpaperPatternTotals() {
    let grand = 0;
    document.querySelectorAll('#qpPatternList .qp-pat-row').forEach(row => {
      const chk = row.querySelector('.qp-type');
      const cntEl = row.querySelector('.qp-cnt');
      const attEl = row.querySelector('.qp-att');
      const mkEl = row.querySelector('.qp-mk');
      const totEl = row.querySelector('.qp-row-tot');
      let cnt = Math.max(1, parseInt(cntEl.value || '1', 10));
      let att = Math.max(1, parseInt(attEl.value || '1', 10));
      if (att > cnt) { att = cnt; attEl.value = String(cnt); }
      const mk = Math.max(1, parseInt(mkEl.value || '1', 10));
      const rowTot = att * mk;
      totEl.textContent = `${rowTot}M`;
      row.style.opacity = chk.checked ? '1' : '0.5';
      if (chk.checked) grand += rowTot;
    });
    if ($('qpMarks') && grand > 0) $('qpMarks').value = String(grand);
  }

  function wireQpaperEvents() {
    if (!$('qpGenerateBtn')) return;
    document.querySelectorAll('#qpPatternList input').forEach(el => {
      el.addEventListener('input', syncQpaperPatternTotals);
      el.addEventListener('change', syncQpaperPatternTotals);
    });
    syncQpaperPatternTotals();

    $('qpToggleAnswersBtn').onclick = () => {
      QP.showAns = !QP.showAns;
      $('qpToggleAnswersBtn').textContent = QP.showAns ? 'Hide Answers' : 'Show Answers';
      renderQpaperBody();
    };

    $('qpGenerateBtn').onclick = async () => {
      const btn = $('qpGenerateBtn');
      const subject = $('qpSubject').value.trim();
      const topics = $('qpTopics').value.trim();
      const file = $('qpFileInput').files[0];
      if (!subject && !topics && !file) return toast('Enter a subject, topics, or upload a syllabus (DOCX, PDF, TXT, Image).', 'error');

      const pattern = [];
      const qtypes = [];
      document.querySelectorAll('#qpPatternList .qp-pat-row').forEach(row => {
        const chk = row.querySelector('.qp-type');
        if (!chk.checked) return;
        const tkey = row.dataset.qtype;
        const count = Math.max(1, parseInt(row.querySelector('.qp-cnt').value || '5', 10));
        const attempt = Math.max(1, Math.min(count, parseInt(row.querySelector('.qp-att').value || String(count), 10)));
        const marks_each = Math.max(1, parseInt(row.querySelector('.qp-mk').value || '2', 10));
        qtypes.push(tkey);
        pattern.push({ type: tkey, count, attempt, marks_each });
      });
      if (!pattern.length) return toast('Select at least one question type.', 'error');

      btn.disabled = true;
      btn.textContent = 'Generating paper…';
      try {
        const payload = {
          subject,
          topics,
          total_marks: Number($('qpMarks').value || 50),
          duration: $('qpDuration').value.trim() || '2 Hours',
          difficulty: $('qpDifficulty').value,
          sets_count: Number($('qpSetsCount').value || 1),
          question_types: qtypes,
          pattern,
          include_solutions: $('qpIncludeSol').checked,
        };
        if (file) {
          payload.file_name = file.name;
          payload.file_data = await readFileAsBase64(file);
        }
        const d = await api('/api/studio/qpaper/generate', 'POST', payload);
        QP.paper = d.paper;
        QP.setIdx = 0;
        renderQpaperBody();
        loadSavedQpapers();
        refreshStudioQuotas();
        toast('Question paper generated!', 'success');
      } catch (err) { toast(err.message, 'error'); refreshStudioQuotas(); }
      finally { btn.disabled = false; btn.textContent = 'Generate Question Paper'; refreshStudioQuotas(); }
    };

    $('qpSaveBtn').onclick = async () => {
      if (!QP.paper) return;
      try {
        const d = await api(`/api/studio/qpaper/${QP.paper.id}`, 'PUT', {
          subject: QP.paper.subject,
          total_marks: QP.paper.total_marks,
          duration: QP.paper.duration,
          difficulty: QP.paper.difficulty,
          sets: QP.paper.sets,
        });
        QP.paper = d.paper;
        loadSavedQpapers();
        toast('Question paper saved!', 'success');
      } catch (err) { toast(err.message, 'error'); }
    };
    $('qpExpPdfBtn').onclick = () => exportQpaperFile('pdf').catch(e => toast(e.message, 'error'));
    $('qpExpDocxBtn').onclick = () => exportQpaperFile('docx').catch(e => toast(e.message, 'error'));
  }

  window.initMindmapView = async () => {
    await ensureStudioStatus();
    refreshStudioQuotas();
    loadSavedMindmaps();
  };

  window.initQpaperView = async () => {
    await ensureStudioStatus();
    refreshStudioQuotas();
    loadSavedQpapers();
  };

  document.querySelectorAll('[data-go-billing]').forEach(btn => {
    btn.addEventListener('click', () => {
      if (typeof window.switchView === 'function') window.switchView('billing');
      else if ($('navBilling')) $('navBilling').click();
    });
  });

  ['pptFileInput', 'pptRefFileInput', 'docsRefFileInput', 'mmFileInput', 'qpFileInput'].forEach(id => {
    const inp = $(id);
    if (!inp) return;
    inp.addEventListener('change', () => {
      const f = inp.files && inp.files[0];
      if (f && !validateStudioFile(f)) inp.value = '';
    });
  });

  wirePptEvents();
  wireDocsEvents();
  wireQaConvertEvents();
  wireMindmapEvents();
  wireQpaperEvents();
  if (S.token) setTimeout(() => refreshStudioQuotas(), 400);
})();
