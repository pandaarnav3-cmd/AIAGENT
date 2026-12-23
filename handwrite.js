/* PANDAOX AI HandWrite Studio — Personal Handwriting Font & Document Converter */
(() => {
  const MAX_BYTES = 5 * 1024 * 1024;
  const HW = {
    profile: null,
    quota: null,
    cells: [],
    lastConversion: null,
    lastPreviews: [],
    activePage: 0,
  };

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  function readAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      if (!file) return reject(new Error('No file selected.'));
      if (file.size > MAX_BYTES) return reject(new Error(`"${file.name}" exceeds the 5 MB limit.`));
      const fr = new FileReader();
      fr.onload = () => resolve(fr.result);
      fr.onerror = () => reject(new Error('Could not read file.'));
      fr.readAsDataURL(file);
    });
  }

  async function hwFetchBlob(path) {
    const res = await fetch(API_BASE + path, {
      headers: { Authorization: 'Bearer ' + S.token },
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.error || 'Download failed.');
    }
    return res.blob();
  }

  function applyHandwriteQuota(q) {
    HW.quota = q;
    const badge = $('hwQuotaBadge');
    const navLock = $('navHandwriteLock');
    const banner = $('hwLockBanner');
    const lockMsg = $('hwLockMsg');
    const isLocked = !q || !q.enabled || !q.can_use;
    if (navLock) navLock.hidden = !isLocked;
    if (banner) {
      banner.hidden = !isLocked;
      if (isLocked && lockMsg) {
        lockMsg.textContent = q?.reason || 'AI HandWrite Studio is locked on your current plan. Upgrade to a paid plan or contact admin.';
      }
    }
    if (badge && q) {
      if (!q.enabled || q.limit === 0) {
        badge.className = 'pill bad';
        badge.textContent = q.requires_plan ? '🔒 Locked (Paid Plan)' : 'HandWrite: Off';
      } else if (q.is_unlimited) {
        badge.className = 'pill good';
        badge.textContent = `∞ Unlimited (${q.used} used today)`;
      } else if (q.can_use) {
        badge.className = 'pill good';
        badge.textContent = `${q.remaining} / ${q.limit} left today`;
      } else {
        badge.className = 'pill bad';
        badge.textContent = `🔒 Daily Limit (${q.used}/${q.limit})`;
      }
    }
    ['hwAnalyzeBtn', 'hwGenFontBtn', 'hwConvertBtn', 'hwRegenBtn'].forEach(id => {
      if ($(id)) $(id).disabled = isLocked;
    });
  }

  function renderProfileCard() {
    const p = HW.profile || { profile_status: 'Not Created' };
    const st = p.profile_status || 'Not Created';
    const pill = $('hwStatusPill');
    if (pill) {
      pill.textContent = st;
      pill.className = 'pill ' + (st === 'Completed' ? 'good' : (st === 'Failed' ? 'bad' : ''));
    }
    if ($('hwCreatedAt')) $('hwCreatedAt').textContent = p.created_at ? new Date(p.created_at).toLocaleString() : '—';
    if ($('hwUpdatedAt')) $('hwUpdatedAt').textContent = p.updated_at ? new Date(p.updated_at).toLocaleString() : '—';
    if ($('hwCharCount')) $('hwCharCount').textContent = p.char_count ? `${p.char_count} characters` : '—';
    if ($('hwProfileId')) $('hwProfileId').textContent = p.profile_id || '—';

    const prevImg = $('hwSamplePreview');
    const prevEmpty = $('hwSampleEmpty');
    if (prevImg && prevEmpty) {
      if (p.sample_preview) {
        prevImg.src = p.sample_preview;
        prevImg.hidden = false;
        prevEmpty.hidden = true;
      } else {
        prevImg.hidden = true;
        prevEmpty.hidden = false;
      }
    }
    if ($('hwOpenCreatorBtn')) {
      $('hwOpenCreatorBtn').textContent = st === 'Completed' ? 'Update Handwriting Profile' : 'Create Handwriting Profile';
    }
    if ($('hwDelProfileBtn')) $('hwDelProfileBtn').hidden = st === 'Not Created';
    if ($('hwConvertCard')) $('hwConvertCard').classList.toggle('hw-disabled', st !== 'Completed');
  }

  function renderVerificationGrid(analysis) {
    const wrap = $('hwVerifyWrap');
    const grid = $('hwCharGrid');
    const warn = $('hwAnalyzeWarnings');
    if (!wrap || !grid) return;
    wrap.hidden = false;
    HW.cells = analysis.cells || [];

    if (warn) {
      const msgs = analysis.warnings || [];
      warn.hidden = !msgs.length;
      warn.innerHTML = msgs.map(m => `<div>⚠ ${esc(m)}</div>`).join('');
    }
    if ($('hwAnalyzeSummary')) {
      $('hwAnalyzeSummary').textContent = `Detected ${analysis.detected_count} / ${analysis.total_expected} characters (${analysis.ok_count} clean, blur score ${analysis.blur_score}). Review or fix any character below before generating your font.`;
    }

    grid.innerHTML = '';
    HW.cells.forEach((cell, i) => {
      const card = document.createElement('div');
      card.className = `hw-cell-card ${cell.status}`;
      card.innerHTML = `
        <div class="hw-cell-img-wrap">
          ${cell.preview ? `<img src="${cell.preview}" alt="${esc(cell.expected_char)}">` : '<span class="muted small">Empty</span>'}
        </div>
        <div class="hw-cell-foot">
          <span class="muted small">Exp: <b>${esc(cell.expected_char)}</b></span>
          <input type="text" maxlength="1" class="hw-char-inp" data-idx="${i}" value="${esc(cell.assigned_char)}" title="Assigned character">
        </div>
      `;
      card.querySelector('.hw-char-inp').addEventListener('input', e => {
        HW.cells[i].assigned_char = e.target.value;
      });
      grid.appendChild(card);
    });
  }

  function renderConversionPreview() {
    const box = $('hwPreviewBox');
    const img = $('hwPreviewImg');
    const lbl = $('hwPageLabel');
    if (!box || !img) return;
    const total = HW.lastPreviews.length;
    if (!total && !HW.lastConversion) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    const pageCount = HW.lastConversion ? HW.lastConversion.page_count : total;
    if (HW.activePage < 0) HW.activePage = 0;
    if (HW.activePage >= pageCount) HW.activePage = Math.max(0, pageCount - 1);

    if (HW.lastPreviews[HW.activePage]) {
      img.src = HW.lastPreviews[HW.activePage];
    } else if (HW.lastConversion) {
      hwFetchBlob(`/api/handwriting/page/${HW.lastConversion.conversion_id}/${HW.activePage + 1}`)
        .then(blob => { img.src = URL.createObjectURL(blob); })
        .catch(() => {});
    }
    if (lbl) lbl.textContent = `Page ${HW.activePage + 1} of ${Math.max(1, pageCount)}`;
    if ($('hwPrevPageBtn')) $('hwPrevPageBtn').disabled = HW.activePage <= 0;
    if ($('hwNextPageBtn')) $('hwNextPageBtn').disabled = HW.activePage >= pageCount - 1;
  }

  async function loadHandwriteData() {
    if (!S.token) return;
    try {
      const [pRes, hRes] = await Promise.all([
        api('/api/handwriting/profile'),
        api('/api/handwriting/history'),
      ]);
      HW.profile = pRes.profile;
      applyHandwriteQuota(pRes.quota);
      renderProfileCard();
      renderHistory(hRes.history || []);
    } catch { /* ignore */ }
  }

  function renderHistory(items) {
    const list = $('hwHistoryList');
    if (!list) return;
    list.innerHTML = '';
    if (!items.length) {
      list.innerHTML = '<div class="muted small">No document conversions yet.</div>';
      return;
    }
    items.forEach(item => {
      const row = document.createElement('div');
      row.className = 'saved-mini-item';
      row.innerHTML = `
        <div class="hw-hist-info">
          <strong>${esc(item.original_filename)}</strong>
          <div class="muted small">${esc(item.paper_style)} · ${esc(item.ink_colour)} ink · ${item.page_count} page(s) · ${new Date(item.created_at).toLocaleDateString()}</div>
        </div>
        <div class="btn-row">
          <button type="button" class="btn sm" data-preview>Preview</button>
          <button type="button" class="btn sm primary" data-pdf>PDF</button>
          <button type="button" class="btn sm" data-pngs>PNGs</button>
        </div>
      `;
      row.querySelector('[data-preview]').onclick = () => {
        HW.lastConversion = item;
        HW.lastPreviews = [];
        HW.activePage = 0;
        renderConversionPreview();
      };
      row.querySelector('[data-pdf]').onclick = async () => {
        try {
          const blob = await hwFetchBlob(`/api/handwriting/download/${item.conversion_id}?format=pdf`);
          downloadBlob(blob, `handwritten_${item.conversion_id}.pdf`);
        } catch (e) { toast(e.message, 'error'); }
      };
      row.querySelector('[data-pngs]').onclick = async () => {
        try {
          const blob = await hwFetchBlob(`/api/handwriting/download/${item.conversion_id}?format=pngs`);
          downloadBlob(blob, `handwritten_${item.conversion_id}_pages.zip`);
        } catch (e) { toast(e.message, 'error'); }
      };
      list.appendChild(row);
    });
  }

  async function runConversion() {
    const file = $('hwDocFile')?.files?.[0];
    if (!file) return toast('Please upload a PDF, DOCX, or TXT document.', 'error');
    const btn = $('hwConvertBtn');
    btn.disabled = true;
    btn.textContent = 'Converting to handwriting…';
    try {
      const b64 = await readAsDataUrl(file);
      const d = await api('/api/handwriting/convert', 'POST', {
        file_name: file.name,
        file_data: b64,
        paper_style: $('hwPaperStyle').value,
        ink_colour: $('hwInkColour').value,
        font_size: Number($('hwFontSize').value || 28),
        line_spacing: Number($('hwLineSpacing').value || 1.45),
        margin: $('hwMargin').value,
      });
      HW.lastConversion = d.conversion;
      HW.lastPreviews = d.page_previews || [];
      HW.activePage = 0;
      if (d.quota) applyHandwriteQuota(d.quota);
      renderConversionPreview();
      loadHandwriteData();
      toast(`Converted ${d.conversion.page_count} handwritten page(s)!`, 'success');
    } catch (err) {
      toast(err.message, 'error');
      loadHandwriteData();
    } finally {
      btn.disabled = HW.quota ? !HW.quota.can_use : false;
      btn.textContent = 'Convert Document';
    }
  }

  function wireHandwriteEvents() {
    if (!$('panelHandwrite')) return;

    $('hwDownloadTemplateBtn').onclick = async () => {
      try {
        const blob = await hwFetchBlob('/api/handwriting/template');
        downloadBlob(blob, 'PANDAOX_Handwriting_Template.png');
        toast('Template downloaded! Fill each box clearly and upload it.', 'success');
      } catch (e) { toast(e.message, 'error'); }
    };

    $('hwOpenCreatorBtn').onclick = () => {
      const c = $('hwCreatorCard');
      if (c) c.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    };

    $('hwDelProfileBtn').onclick = async () => {
      if (!confirm('Delete your personal handwriting profile and custom font?')) return;
      try {
        await api('/api/handwriting/profile', 'DELETE');
        HW.cells = [];
        if ($('hwVerifyWrap')) $('hwVerifyWrap').hidden = true;
        toast('Handwriting profile deleted.', 'success');
        loadHandwriteData();
      } catch (e) { toast(e.message, 'error'); }
    };

    $('hwSampleFile').onchange = () => {
      const f = $('hwSampleFile').files[0];
      if (f && f.size > MAX_BYTES) {
        toast(`"${f.name}" exceeds the 5 MB limit.`, 'error');
        $('hwSampleFile').value = '';
      }
    };
    $('hwDocFile').onchange = () => {
      const f = $('hwDocFile').files[0];
      if (f && f.size > MAX_BYTES) {
        toast(`"${f.name}" exceeds the 5 MB limit.`, 'error');
        $('hwDocFile').value = '';
      }
    };

    $('hwAnalyzeBtn').onclick = async () => {
      const f = $('hwSampleFile').files[0];
      if (!f) return toast('Please select your filled handwriting template image (PNG/JPG).', 'error');
      const btn = $('hwAnalyzeBtn');
      btn.disabled = true;
      btn.textContent = 'Analyzing characters…';
      try {
        const b64 = await readAsDataUrl(f);
        await api('/api/handwriting/upload-sample', 'POST', { file_name: f.name, file_data: b64 });
        const res = await api('/api/handwriting/analyze', 'POST', {});
        renderVerificationGrid(res.analysis);
        toast(`Analyzed ${res.analysis.detected_count} characters! Verify below and generate your font.`, 'success');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        btn.disabled = HW.quota ? !HW.quota.can_use : false;
        btn.textContent = 'Upload & Analyze Handwriting';
      }
    };

    $('hwGenFontBtn').onclick = async () => {
      if (!HW.cells.length) return toast('Analyze a handwriting sample first.', 'error');
      const btn = $('hwGenFontBtn');
      btn.disabled = true;
      btn.textContent = 'Building .TTF font…';
      try {
        const mappings = HW.cells
          .filter(c => c.glyph_file && c.assigned_char)
          .map(c => ({ assigned_char: c.assigned_char, glyph_file: c.glyph_file }));
        const res = await api('/api/handwriting/generate-font', 'POST', { mappings });
        HW.profile = res.profile;
        renderProfileCard();
        toast(`Personal handwriting font generated (${res.char_count} characters)!`, 'success');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        btn.disabled = HW.quota ? !HW.quota.can_use : false;
        btn.textContent = 'Generate Personal Font (.TTF)';
      }
    };

    $('hwConvertBtn').onclick = runConversion;
    $('hwRegenBtn').onclick = runConversion;

    $('hwPrevPageBtn').onclick = () => { HW.activePage--; renderConversionPreview(); };
    $('hwNextPageBtn').onclick = () => { HW.activePage++; renderConversionPreview(); };

    $('hwDownloadPdfBtn').onclick = async () => {
      if (!HW.lastConversion) return;
      try {
        const blob = await hwFetchBlob(`/api/handwriting/download/${HW.lastConversion.conversion_id}?format=pdf`);
        downloadBlob(blob, `handwritten_${HW.lastConversion.conversion_id}.pdf`);
      } catch (e) { toast(e.message, 'error'); }
    };
    $('hwDownloadPngsBtn').onclick = async () => {
      if (!HW.lastConversion) return;
      try {
        const blob = await hwFetchBlob(`/api/handwriting/download/${HW.lastConversion.conversion_id}?format=pngs`);
        downloadBlob(blob, `handwritten_${HW.lastConversion.conversion_id}_pages.zip`);
      } catch (e) { toast(e.message, 'error'); }
    };
  }

  window.initHandwriteView = async () => {
    await loadHandwriteData();
  };

  window.refreshHandwriteQuota = async () => {
    if (!S.token) return;
    try {
      const q = await api('/api/handwriting/quota');
      applyHandwriteQuota(q);
    } catch { /* ignore */ }
  };

  wireHandwriteEvents();
  if (S.token) setTimeout(() => window.refreshHandwriteQuota(), 500);
})();
