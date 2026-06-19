/* =====================================================================
   Job Intelligence Platform — Dashboard
   ===================================================================== */
const API = '/api/v1';

const EXP_LEVELS = [
    { value: 'internship',   label: 'Internship' },
    { value: 'fresher',      label: 'Fresher (0-1)' },
    { value: 'entry_level',  label: 'Entry (0-2)' },
    { value: 'early_career', label: 'Early (1-3)' },
    { value: 'mid_level',    label: 'Mid (3-5)' },
    { value: 'senior',       label: 'Senior (5+)' },
    { value: 'lead',         label: 'Lead / Principal' },
];

const TRUST_TIERS = [
    { value: 'highly_trusted', label: 'Highly Trusted (95+)', color: 'var(--trust-high)' },
    { value: 'trusted',        label: 'Trusted (80+)',        color: 'var(--trust-mid)'  },
    { value: 'partial',        label: 'Partial (60+)',        color: 'var(--trust-low)'  },
];

/* ── Fetch helper ──────────────────────────────────────────────────── */
async function fetchJSON(url, opts) {
    const res = await fetch(url, opts);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
}

/* ── Initialise filter panels ──────────────────────────────────────── */
function initFilters() {
    // Experience levels
    const expEl = document.getElementById('exp-filters');
    expEl.innerHTML = EXP_LEVELS.map(l => `
        <label class="check-row">
            <input type="checkbox" class="exp-level" value="${l.value}" onchange="loadJobs()">
            ${l.label}
        </label>`).join('');

    // Trust tier radios
    const tierEl = document.getElementById('trust-tier-filters');
    tierEl.innerHTML = `
        <label class="check-row">
            <input type="radio" name="trust-tier" value="" checked onchange="loadJobs()">
            All trust levels
        </label>` +
        TRUST_TIERS.map(t => `
        <label class="check-row">
            <input type="radio" name="trust-tier" value="${t.value}" onchange="loadJobs()">
            <span class="trust-dot" style="background:${t.color}"></span>${t.label}
        </label>`).join('');
}

async function loadFilterOptions() {
    try {
        const opts = await fetchJSON(`${API}/jobs/filters/options`);
        populateSelect('filter-country', opts.countries);
        populateSelect('filter-state', opts.states || []);
        populateSelect('filter-city', opts.cities);
        populateSelect('filter-source', opts.sources || []);
    } catch (e) { console.warn('filter options failed', e); }
}

function populateSelect(id, items) {
    const el = document.getElementById(id);
    if (!el) return;
    items.forEach(val => {
        const o = document.createElement('option');
        o.value = val; o.textContent = val;
        el.appendChild(o);
    });
}

/* ── Query builder ─────────────────────────────────────────────────── */
function selectedExperienceLevels() {
    return [...document.querySelectorAll('.exp-level:checked')].map(el => el.value);
}

function selectedTrustTier() {
    const el = document.querySelector('input[name="trust-tier"]:checked');
    return el ? el.value : '';
}

function buildJobQueryParams() {
    const params = new URLSearchParams();
    params.set('limit', '50');

    const score = document.getElementById('filter-score').value;
    if (score) params.set('min_score', score);

    const trust = document.getElementById('filter-trust').value;
    if (trust) params.set('min_trust', trust);

    const tier = selectedTrustTier();
    if (tier) params.set('trust_tier', tier);

    const fresh = document.getElementById('filter-fresh').value;
    if (fresh) params.set('fresh_days', fresh);

    if (document.getElementById('filter-official-only').checked)
        params.set('official_only', 'true');

    if (document.getElementById('fresher-only').checked)
        params.set('fresher_friendly', 'true');

    selectedExperienceLevels().forEach(l => params.append('experience_levels', l));

    const country = document.getElementById('filter-country').value;
    if (country) params.set('country', country);
    const state = document.getElementById('filter-state').value;
    if (state) params.set('state', state);
    const city = document.getElementById('filter-city').value;
    if (city) params.set('city', city);

    if (document.getElementById('filter-remote').checked)  params.set('remote', 'true');
    if (document.getElementById('filter-hybrid').checked)  params.set('hybrid', 'true');
    if (document.getElementById('filter-onsite').checked)  params.set('onsite', 'true');
    if (document.getElementById('filter-visa').checked)         params.set('visa_sponsorship', 'true');
    if (document.getElementById('filter-relocation').checked)   params.set('relocation_support', 'true');
    if (document.getElementById('filter-international').checked) params.set('international_accepted', 'true');
    if (document.getElementById('india-first').checked)    params.set('india_first', 'true');

    const source = document.getElementById('filter-source').value;
    if (source) params.set('source', source);

    return params;
}

/* ── Stats ─────────────────────────────────────────────────────────── */
async function loadStats() {
    try {
        const s = await fetchJSON(`${API}/dashboard/stats`);
        setText('verified-jobs',   s.verified_jobs);
        setText('fresher-jobs',    s.fresher_friendly_jobs ?? '—');
        setText('high-match',      s.high_match_jobs);
        setText('internships',     s.internships);
        setText('remote-jobs',     s.remote_jobs);
        setText('visa-jobs',       s.visa_sponsorship_jobs);
        setText('highly-trusted',  s.highly_trusted_jobs ?? '—');
        setText('trusted-jobs',    s.trusted_jobs ?? '—');
        setText('official-source', s.official_source_jobs ?? '—');
        if (s.avg_trust_score != null)
            setText('avg-trust', s.avg_trust_score.toFixed(1));
    } catch (e) { console.error('stats failed', e); }
}

function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
}

/* ── Job list ──────────────────────────────────────────────────────── */
async function loadJobs() {
    try {
        const params = buildJobQueryParams();
        const data = await fetchJSON(`${API}/jobs?${params}`);
        document.getElementById('job-count').textContent = `(${data.total})`;
        renderJobs(data.items);
    } catch (e) { console.error('jobs failed', e); }
}

async function runSearch() {
    const q = document.getElementById('nl-search').value.trim();
    if (!q) { loadJobs(); return; }
    try {
        const body = {
            q,
            india_first:     document.getElementById('india-first').checked,
            strict:          document.getElementById('strict-search').checked,
            min_score:       document.getElementById('filter-score').value
                             ? Number(document.getElementById('filter-score').value) : null,
            min_trust:       document.getElementById('filter-trust').value
                             ? Number(document.getElementById('filter-trust').value) : null,
            official_only:   document.getElementById('filter-official-only').checked,
            fresh_days:      document.getElementById('filter-fresh').value
                             ? Number(document.getElementById('filter-fresh').value) : null,
            fresher_friendly: document.getElementById('fresher-only').checked || null,
        };
        const data = await fetchJSON(`${API}/jobs/search`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        document.getElementById('job-count').textContent = `(${data.total})`;
        renderJobs(data.items);
    } catch (e) { alert('Search failed'); }
}

/* ── Render ────────────────────────────────────────────────────────── */
function expLabel(level) {
    const found = EXP_LEVELS.find(e => e.value === level);
    return found ? found.label : (level || 'Unknown');
}

function workMode(job) {
    if (job.is_remote) return 'Remote';
    if (job.is_hybrid) return 'Hybrid';
    if (job.is_onsite) return 'Onsite';
    return job.work_mode || '—';
}

function trustBadge(job) {
    const score = job.trust_score;
    const tier  = job.trust_tier;
    if (score == null) return '';

    let cls = 'trust-unknown';
    let icon = '?';
    if (score >= 95)      { cls = 'trust-high'; icon = '✦'; }
    else if (score >= 80) { cls = 'trust-mid';  icon = '●'; }
    else if (score >= 60) { cls = 'trust-low';  icon = '◐'; }
    else                  { cls = 'trust-none'; icon = '○'; }

    const label = tier === 'highly_trusted' ? 'Highly Trusted'
                : tier === 'trusted'         ? 'Trusted'
                : tier === 'partial'         ? 'Partial'
                : 'Unverified';

    return `<span class="trust-badge ${cls}" title="Trust score: ${score.toFixed(0)}/100 — ${label}">
                ${icon} ${score.toFixed(0)}
            </span>`;
}

function officialButton(job) {
    const isVerified = job.verification_status === 'verified';
    const officialUrl = job.official_job_url;

    if (isVerified && officialUrl) {
        return `<a href="${escapeHtml(officialUrl)}"
                   target="_blank"
                   rel="noopener noreferrer"
                   class="btn primary sm btn-official"
                   title="Opens verified company/ATS page directly">
                    ✓ View Official Job
                </a>`;
    }

    if (isVerified && (job.official_application_url || job.application_url)) {
        const url = job.official_application_url || job.application_url;
        return `<a href="${escapeHtml(url)}"
                   target="_blank"
                   rel="noopener noreferrer"
                   class="btn secondary sm btn-official-fallback"
                   title="Verified job — using best available URL">
                    ✓ View Job Posting
                </a>`;
    }

    // Not verified — show disabled button
    return `<span class="btn sm btn-unverified" title="Official source not yet confirmed">
                ⚠ Official Source Not Verified
            </span>`;
}

function ageLabel(days) {
    if (days == null) return '';
    if (days === 0)   return 'Today';
    if (days === 1)   return '1d ago';
    if (days <= 7)    return `${days}d ago`;
    if (days <= 30)   return `${Math.round(days / 7)}w ago`;
    return `${Math.round(days / 30)}mo ago`;
}

function renderJobs(jobs) {
    const el = document.getElementById('jobs-list');
    if (!jobs.length) {
        el.innerHTML = '<p class="empty">No jobs match your filters. Try broadening your criteria.</p>';
        return;
    }

    el.innerHTML = jobs.map(job => {
        const company   = job.company?.name || 'Unknown';
        const auth      = job.company?.authenticity_score ?? 0;
        const score     = job.match_score;
        const scoreClass = score >= 85 ? 'score-high' : score >= 75 ? 'score-mid' : '';
        const loc       = job.normalized_location || job.location || 'N/A';
        const salary    = job.salary_min
            ? `${job.salary_currency || ''} ${job.salary_min}${job.salary_max ? '–' + job.salary_max : ''}`.trim()
            : '';
        const age       = ageLabel(job.posting_age_days);

        // Verification indicator
        const verifiedTag = job.verification_status === 'verified'
            ? '<span class="tag tag-verified">✓ Verified</span>'
            : '<span class="tag tag-unverified">⚠ Unverified</span>';

        // ATS source tag
        const atsTag = job.company?.ats_type
            ? `<span class="tag tag-ats">${escapeHtml(job.company.ats_type)}</span>`
            : '';

        return `
<article class="job-card ${job.verification_status === 'verified' ? 'card-verified' : 'card-unverified'}">
    <div class="job-card-header">
        <div class="job-card-title-block">
            <div class="job-title">${escapeHtml(job.title)}</div>
            <div class="job-company">
                ${escapeHtml(company)}
                ${job.company?.discovery_state === 'found' ? '<span class="company-confirmed" title="Company website confirmed">✓</span>' : ''}
                · ${escapeHtml(loc)}
                ${age ? `<span class="age-label">${age}</span>` : ''}
            </div>
        </div>
        <div class="job-card-badges">
            ${score != null ? `<span class="tag ${scoreClass} match-badge">${score.toFixed(0)}/100</span>` : ''}
            ${trustBadge(job)}
        </div>
    </div>

    <div class="job-meta">
        <span class="tag ${job.is_fresher_friendly ? 'tag-green' : ''}">
            ${job.is_fresher_friendly ? '✓ Fresher' : expLabel(job.experience_level)}
        </span>
        <span class="tag">${workMode(job)}</span>
        ${job.visa_sponsorship ? '<span class="tag tag-blue">Visa</span>' : ''}
        ${verifiedTag}
        ${atsTag}
        <span class="tag">${escapeHtml(job.source)}</span>
        ${job.india_priority_score ? `<span class="tag tag-india">🇮🇳 ${job.india_priority_score.toFixed(0)}</span>` : ''}
    </div>

    <div class="job-details">
        ${salary         ? `<span>💰 ${escapeHtml(salary)}</span>`                         : ''}
        ${job.selected_resume ? `<span>📄 ${escapeHtml(job.selected_resume)}</span>`       : ''}
        ${job.trust_score != null ? `<span class="trust-detail">Trust: ${job.trust_score.toFixed(0)}/100</span>` : ''}
        ${job.official_job_url ? '<span class="official-confirmed">🔗 Official URL confirmed</span>' : ''}
    </div>

    <div class="job-actions">
        ${officialButton(job)}
        <button onclick="applyViaEngine('${job.id}')"
                class="btn sm"
                ${job.verification_status !== 'verified' ? 'disabled title="Only verified jobs can be auto-applied"' : ''}>
            Auto Apply
        </button>
        <button onclick="reverifyJob('${job.id}')" class="btn sm" title="Re-run verification">Reverify</button>
        <button onclick="saveJob('${job.id}')"     class="btn sm">Save</button>
        <button onclick="viewMatches('${job.id}')" class="btn sm">Match</button>
        <button onclick="viewVerification('${job.id}')" class="btn sm">Verify Logs</button>
    </div>
</article>`;
    }).join('');
}

/* ── Actions ───────────────────────────────────────────────────────── */
async function viewMatches(jobId) {
    try {
        const matches = await fetchJSON(`${API}/jobs/${jobId}/matches`);
        if (!matches.length) { alert('No match analysis yet — sync resumes.'); return; }
        const top = matches[0];
        alert(`Top match: ${top.overall_score.toFixed(1)}/100\n${top.reasoning || ''}\nMatched: ${(top.matched_skills || []).join(', ')}`);
    } catch (e) { alert('Could not load match analysis'); }
}

async function viewVerification(jobId) {
    try {
        const data = await fetchJSON(`${API}/jobs/${jobId}/verification-logs`);
        const lines = [
            `Verification: ${data.verification_status.toUpperCase()}`,
            `Trust Score:  ${data.trust_score != null ? data.trust_score.toFixed(1) + '/100 (' + (data.trust_tier || '?') + ')' : 'N/A'}`,
            `Official URL: ${data.official_job_url || '(not found)'}`,
            `Last checked: ${data.last_verified_at ? new Date(data.last_verified_at).toLocaleString() : 'never'}`,
            '',
            '── Step logs ──',
            ...(data.logs || []).map(l => `[${l.status.toUpperCase()}] ${l.step}: ${l.message}`),
        ];
        alert(lines.join('\n'));
    } catch (e) { alert('Could not load verification logs'); }
}

async function reverifyJob(jobId) {
    try {
        const data = await fetchJSON(`${API}/jobs/${jobId}/verify`, { method: 'POST' });
        alert(`Re-verification complete.\nStatus: ${data.verification_status}\nTrust: ${data.trust_score != null ? data.trust_score.toFixed(1) + '/100' : 'N/A'}\nOfficial URL: ${data.official_job_url || '(none)'}`);
        loadJobs();
        loadStats();
    } catch (e) { alert('Reverification failed'); }
}

async function saveJob(jobId) {
    try {
        await fetchJSON(`${API}/jobs/${jobId}/save`, { method: 'POST' });
        alert('Job saved');
    } catch (e) { alert('Save failed'); }
}

async function enrichJobs() {
    try {
        const res = await fetch(`${API}/jobs/enrich-all`, { method: 'POST' });
        const data = await res.json();
        alert(data.message || 'Enrichment queued.');
        setTimeout(() => { loadStats(); loadJobs(); loadFilterOptions(); }, 3000);
    } catch (e) { alert('Enrichment failed'); }
}

async function runLinkHealthCheck() {
    try {
        await fetch(`${API}/jobs/health-check`, { method: 'POST' });
        alert('Link health check queued. Expired jobs will be marked automatically.');
        setTimeout(() => { loadStats(); loadJobs(); }, 5000);
    } catch (e) { alert('Health check failed'); }
}

async function verifyPending() {
    try {
        await fetch(`${API}/jobs/verify-pending`, { method: 'POST' });
        alert('Verification queued for all pending jobs.');
        setTimeout(loadStats, 3000);
    } catch (e) { alert('Verify pending failed'); }
}

async function syncResumes() {
    try {
        const data = await fetchJSON(`${API}/resumes/sync`, { method: 'POST' });
        alert(`Synced ${data.synced} resumes. Rescored ${data.rescore?.jobs_scored || 0} jobs.`);
        loadStats(); loadJobs();
    } catch (e) { alert('Resume sync failed'); }
}

async function triggerCrawl() {
    try {
        await fetch(`${API}/crawl/trigger`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                sources: [
                    'remoteok', 'greenhouse', 'lever', 'ashby',
                    'naukri', 'hirist', 'internshala', 'cutshort',
                ],
            }),
        });
        alert('Crawl started in background.');
    } catch (e) { alert('Crawl trigger failed'); }
}

async function applyViaEngine(jobId) {
    try {
        const data = await fetchJSON(`${API}/jobs/${jobId}/apply`, { method: 'POST' });
        alert(`Application: ${data.status}${data.is_dry_run ? ' (dry run)' : ''}`);
    } catch (e) { alert('Application failed: ' + (e.message || e)); }
}

/* ── Utility ───────────────────────────────────────────────────────── */
function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str || '';
    return div.innerHTML;
}

/* ── Boot ──────────────────────────────────────────────────────────── */
initFilters();
loadFilterOptions();
loadStats();
loadJobs();
