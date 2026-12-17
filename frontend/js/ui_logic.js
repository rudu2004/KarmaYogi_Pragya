// /frontend/js/ui_logic.js
// Full dynamic UI logic for Karmayogi Pragya

const BACKEND = window.location.origin + '/api/v1';

function _safeQuizHtml(str) {
    const d = document.createElement('div');
    d.textContent = (str || '').toString();
    return d.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function _preferredScrollBehavior() {
    return (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) ? 'auto' : 'smooth';
}

// ─── Shared: render quiz cards (used by both live and fallback) ───────────────
function _buildQuizHTML(questions, isFallbackMode = false) {
    const lang = localStorage.getItem('selected_language') || 'en';
    const isHi = lang === 'hi';
    const letters = ['A', 'B', 'C', 'D', 'E'];

    let html = '<div id="questionsWrapper">';

    if (isFallbackMode) {
        html += `
        <div class="alert alert-info border-0 shadow-sm d-flex align-items-center gap-3 mb-4 rounded-3" role="status">
            <i class="fa-solid fa-bolt text-primary fs-5"></i>
            <div>
                <strong class="d-block">${isHi ? 'ऑफ़लाइन / फ़ास्ट-मोड मूल्यांकन लोड किया गया' : 'Offline / Fast-Mode Assessment Loaded'}</strong>
                <span class="small text-muted">${isHi ? 'प्रतिक्रिया समय सीमा पार हो गई; कैलिब्रेटेड स्थानीय प्रश्न सेट तुरंत लोड किया गया।' : 'Live AI tier timed out — seamlessly loaded calibrated local diagnostic questions.'}</span>
            </div>
        </div>`;
    }

    questions.forEach((q, index) => {
        const levelColor =
            q.difficulty === 'Easy' ? 'success' :
                q.difficulty === 'Medium' ? 'warning' : 'danger';

        html += `
        <div class="card card-karmayogi mb-4 shadow-sm animate-fade-in quiz-question-card" data-qindex="${index}" tabindex="0">
            <div class="card-header bg-transparent border-bottom-0 pt-3 pb-1 d-flex justify-content-between align-items-center flex-wrap gap-2">
                <h5 class="mb-0 fw-bold">Question ${index + 1} <span class="text-muted fw-normal fs-6">/ ${questions.length}</span></h5>
                <div class="d-flex gap-2 align-items-center">
                    <span class="badge bg-${levelColor}">${_safeQuizHtml(q.difficulty)}</span>
                    <span class="badge bg-secondary">${_safeQuizHtml(q.competency_tag)}</span>
                </div>
            </div>
            <div class="card-body">
                <p class="fs-5 fw-medium mb-3">${_safeQuizHtml(q.question)}</p>
                <div class="options-container mt-2">`;

        (Array.isArray(q.options) ? q.options : []).forEach((opt, optIndex) => {
            const letter = letters[optIndex] || String(optIndex + 1);
            const isUnsure = optIndex === 4 || /don't know|need guidance|मुझे नहीं पता/i.test(opt);
            const extraCls = isUnsure ? ' option-unsure' : '';
            const safeOpt = _safeQuizHtml(opt);
            html += `
                <div class="form-check mb-2 custom-radio-wrapper${extraCls} p-3 border rounded" style="cursor:pointer;">
                    <input class="form-check-input" type="radio"
                           name="question_${index}" id="q${index}_opt${optIndex}"
                           value="${safeOpt}">
                    <span class="option-letter-badge ms-2 me-2">${letter}</span>
                    <label class="form-check-label w-100" for="q${index}_opt${optIndex}"
                           style="cursor:pointer;">${safeOpt}</label>
                </div>`;
        });

        html += `
                </div>
            </div>
        </div>`;
    });

    html += `
        <div class="sticky-bottom bg-white/95 backdrop-blur p-3 border-top rounded-3 d-flex justify-content-between align-items-center mt-4 shadow-sm" style="z-index:10;">
            <span class="small text-muted" id="stickyAnsweredStatus">0 / ${questions.length} answered &middot; Press A-E or 1-5 on a focused card</span>
            <button class="btn btn-primary btn-lg" onclick="window.submitDiagnostic()">
                <i class="fa-solid fa-paper-plane me-2"></i>Submit Diagnostic Assessment
            </button>
        </div>
    </div>`;

    return html;
}

function _updateDiagnosticProgress(totalQuestions) {
    let answered = 0;
    for (let i = 0; i < totalQuestions; i++) {
        if (document.querySelector(`input[name="question_${i}"]:checked`)) answered++;
    }
    const pct = totalQuestions > 0 ? Math.round((answered / totalQuestions) * 100) : 0;
    const bar = document.getElementById('quizProgressBar');
    const txt = document.getElementById('quizProgressText');
    const sticky = document.getElementById('stickyAnsweredStatus');
    if (bar) {
        bar.style.width = `${pct}%`;
        bar.setAttribute('aria-valuenow', String(pct));
    }
    if (txt) txt.textContent = `${answered} / ${totalQuestions} Answered`;
    if (sticky) sticky.textContent = `${answered} / ${totalQuestions} answered · Press A-E or 1-5 on a focused card`;
}

function _attachRadioListeners() {
    const total = (window.currentQuizQuestions || []).length || 10;
    document.querySelectorAll('.custom-radio-wrapper').forEach(wrapper => {
        wrapper.addEventListener('click', function (e) {
            const radio = this.querySelector('input[type="radio"]');
            if (e.target.tagName !== 'INPUT') {
                radio.checked = true;
            }
            const name = radio.getAttribute('name');
            document.querySelectorAll(`input[name="${name}"]`).forEach(inp => {
                inp.closest('.custom-radio-wrapper').classList.remove('active-radio', 'bg-light', 'border-primary');
            });
            this.classList.add('active-radio');
            _updateDiagnosticProgress(total);
        });
    });

    // Keyboard shortcuts (1-5 or A-E) when a question card has focus
    document.querySelectorAll('.quiz-question-card').forEach(card => {
        card.addEventListener('keydown', function (e) {
            const key = e.key.toLowerCase();
            const map = { '1': 0, '2': 1, '3': 2, '4': 3, '5': 4, 'a': 0, 'b': 1, 'c': 2, 'd': 3, 'e': 4 };
            if (key in map) {
                const qIndex = this.dataset.qindex;
                const optWrapper = this.querySelector(`#q${qIndex}_opt${map[key]}`)?.closest('.custom-radio-wrapper');
                if (optWrapper) {
                    e.preventDefault();
                    optWrapper.click();
                }
            }
        });
    });
    _updateDiagnosticProgress(total);
}

// ─── Phase 1: Diagnostic Quiz (assessment.html) ────────────────────────────────
window._isFetchingQuiz = false;
window.renderDiagnosticQuiz = async function () {
    if (window._isFetchingQuiz) {
        console.warn('[renderDiagnosticQuiz] Already fetching. Returning early to prevent duplicate calls.');
        return;
    }
    window._isFetchingQuiz = true;

    try {
        const urlParams = new URLSearchParams(window.location.search);
        const isRetake = urlParams.get('retake') === '1';
        const urlTopic = urlParams.get('topic');
        const urlLang = urlParams.get('lang');

        if (isRetake) {
            sessionStorage.removeItem('assessment_completed');
            sessionStorage.removeItem('assessment_completed_topic');
            sessionStorage.removeItem('kp_competency');
            localStorage.removeItem('assessment_completed');
            localStorage.removeItem('assessment_completed_topic');
            localStorage.removeItem('kp_competency');
            localStorage.removeItem('diagnostic_completed');
            localStorage.removeItem('karmayogi_assessment');
            localStorage.removeItem('assessment_results');
        }
        if (urlTopic) localStorage.setItem('user_topic', urlTopic);
        if (urlLang) localStorage.setItem('selected_language', urlLang);

        const topic = urlTopic || localStorage.getItem('user_topic') || 'Python Programming';
        const lang = urlLang || localStorage.getItem('selected_language') || 'en';

        // Hydrate visible context header immediately BEFORE any completion checks or async requests
        const ctxTopicEl = document.getElementById('assessmentContextTopic');
        if (ctxTopicEl) ctxTopicEl.textContent = topic;

        if (isRetake) {
            try {
                window.history.replaceState({}, document.title, window.location.pathname);
            } catch (_) { }
        }

        const quizContainer = document.getElementById('quizContainer');
        const loadingState = document.getElementById('loadingState');

        // 1. Check if diagnostic already completed for THIS topic (do not reuse completion from a different topic)
        const completedFlag = sessionStorage.getItem('assessment_completed') === 'true'
            || localStorage.getItem('assessment_completed') === 'true'
            || localStorage.getItem('diagnostic_completed') === 'true';
        const completedTopic = (sessionStorage.getItem('assessment_completed_topic')
            || localStorage.getItem('assessment_completed_topic')
            || localStorage.getItem('user_topic')
            || '').trim().toLowerCase();
        const sameTopicCompleted = completedFlag && completedTopic === topic.trim().toLowerCase();

        if (sameTopicCompleted) {
            if (loadingState) loadingState.style.display = 'none';
            if (quizContainer) {
                quizContainer.style.display = 'block';
                quizContainer.innerHTML = `
                <div class="card text-center shadow-sm p-5 border-0">
                    <i class="fa-solid fa-circle-check text-success fa-4x mb-3"></i>
                    <h3 class="fw-bold">Assessment Completed</h3>
                    <p class="text-muted">You have already completed the diagnostic assessment for <strong>${_safeQuizHtml(topic)}</strong>.</p>
                    <div class="mt-4">
                        <button class="btn btn-primary me-2" onclick="window.location.href='dashboard.html'">
                            <i class="fa-solid fa-arrow-right me-1"></i> View Dashboard
                        </button>
                        <button id="retakeAssessmentBtn" class="btn btn-outline-secondary">
                            <i class="fa-solid fa-rotate-right me-1"></i> Retake Assessment
                        </button>
                    </div>
                </div>
            `;

                const retakeBtn = document.getElementById('retakeAssessmentBtn');
                if (retakeBtn) {
                    retakeBtn.onclick = () => {
                        sessionStorage.removeItem('assessment_completed');
                        sessionStorage.removeItem('assessment_completed_topic');
                        sessionStorage.removeItem('kp_competency');
                        localStorage.removeItem('assessment_completed');
                        localStorage.removeItem('assessment_completed_topic');
                        localStorage.removeItem('kp_competency');
                        localStorage.removeItem('diagnostic_completed');
                        localStorage.removeItem('karmayogi_assessment');
                        localStorage.removeItem('assessment_results');
                        window.location.href = `assessment.html?topic=${encodeURIComponent(topic)}&lang=${encodeURIComponent(lang)}&retake=1`;
                    };
                }
            }
            return;
        }

        if (loadingState) loadingState.style.display = 'block';
        if (quizContainer) quizContainer.style.display = 'none';

        // Animated 3-step loading stage ticker
        let stageInterval = null;
        const stages = [
            { step: 1, label: '1. Mapping Domain Competencies...' },
            { step: 2, label: '2. Calibrating Question Difficulty (3 Foundation · 4 Applied · 3 Architecture)...' },
            { step: 3, label: '3. Finalizing Bilingual Assessment...' }
        ];
        let stageIdx = 0;
        const setStageUI = (idx) => {
            const s = stages[idx];
            const stageText = document.getElementById('loadingStageText');
            if (stageText && s) stageText.textContent = s.label;
            for (let k = 1; k <= 3; k++) {
                const pill = document.getElementById(`loadStep${k}`);
                if (pill) {
                    pill.classList.toggle('active', k <= (idx + 1));
                }
            }
        };
        setStageUI(0);
        stageInterval = setInterval(() => {
            stageIdx = Math.min(stageIdx + 1, stages.length - 1);
            setStageUI(stageIdx);
        }, 2800);

        let questions = null;
        let isFallbackMode = false;
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 22000); // 22-second timeout aligned with 18s backend cap

        try {
            const resp = await fetch(`${BACKEND}/diagnostic?topic=${encodeURIComponent(topic)}&lang=${lang}`, {
                signal: controller.signal
            });
            clearTimeout(timeoutId);
            if (!resp.ok) {
                const err = await resp.json().catch(() => ({}));
                throw new Error(err.detail || `HTTP ${resp.status}`);
            }
            const data = await resp.json();
            if (data && Array.isArray(data.questions) && data.questions.length > 0) {
                questions = data.questions;
            } else {
                throw new Error('Backend returned empty questions array');
            }
        } catch (err) {
            clearTimeout(timeoutId);
            console.warn('[renderDiagnosticQuiz] Live fetch timed out or failed — seamlessly engaging local fallback:', err.message);
            isFallbackMode = true;
            questions = _getFallbackQuestions(topic);
        } finally {
            if (stageInterval) clearInterval(stageInterval);
        }

        window._activeDiagnosticContext = { topic, lang };
        let renderedHtml = '';
        try {
            renderedHtml = _buildQuizHTML(questions, isFallbackMode);
        } catch (renderErr) {
            console.warn('[renderDiagnosticQuiz] Live question schema invalid, engaging local fallback:', renderErr.message);
            questions = _getFallbackQuestions(topic);
            renderedHtml = _buildQuizHTML(questions, true);
        }
        window.currentQuizQuestions = questions;

        if (loadingState) loadingState.style.display = 'none';
        if (quizContainer) {
            quizContainer.style.display = 'block';
            quizContainer.innerHTML = renderedHtml;
            _attachRadioListeners();
        }
    } catch (outerErr) {
        console.error('[renderDiagnosticQuiz] Unexpected initialization failure:', outerErr);
        const ctx = window._activeDiagnosticContext || {};
        const fallbackTopic = ctx.topic || localStorage.getItem('user_topic') || 'Core Governance & Data Foundations';
        const fallbackLang = ctx.lang || localStorage.getItem('selected_language') || 'en';
        const fallbackQs = _getFallbackQuestions(fallbackTopic);
        window.currentQuizQuestions = fallbackQs;
        window._activeDiagnosticContext = { topic: fallbackTopic, lang: fallbackLang };
        const ls = document.getElementById('loadingState');
        const qc = document.getElementById('quizContainer');
        if (ls) ls.style.display = 'none';
        if (qc) {
            qc.style.display = 'block';
            qc.innerHTML = _buildQuizHTML(fallbackQs, true);
            _attachRadioListeners();
        }
    } finally {
        window._isFetchingQuiz = false;
    }
};

// ─── Quiz Submission ──────────────────────────────────────────────────────────
window.submitDiagnostic = async function () {
    const questions = window.currentQuizQuestions;
    if (!questions) return;

    // Require all answered
    const unanswered = questions.filter((_, i) =>
        !document.querySelector(`input[name="question_${i}"]:checked`)
    );
    if (unanswered.length > 0) {
        if (typeof Swal !== 'undefined') {
            Swal.fire({ icon: 'warning', title: 'Incomplete', text: `Please answer all ${questions.length} questions.` });
        } else {
            alert(`Please answer all ${questions.length} questions.`);
        }
        return;
    }

    let score = 0;
    const competencies = {};
    const weaknesses = [];

    questions.forEach((q, i) => {
        const selected = document.querySelector(`input[name="question_${i}"]:checked`);
        const tag = q.competency_tag;
        if (!competencies[tag]) competencies[tag] = { total: 0, correct: 0 };
        competencies[tag].total += 1;

        const val = selected ? selected.value : "";
        const expected = (q.correct_option || q.answer || "").toString().trim();
        if (val === "I don't know / Need guidance" || val === "मुझे नहीं पता / मार्गदर्शन चाहिए") {
            if (!weaknesses.includes(tag)) weaknesses.push(tag);
        } else {
            if (val.trim() === expected) {
                score += 1;
                competencies[tag].correct += 1;
            } else {
                if (!weaknesses.includes(tag)) weaknesses.push(tag);
            }
        }
    });

    const total = questions.length || 10;
    const percentage = Math.round((score / total) * 100);
    let skillLevel = percentage >= 70 ? 'Advanced' : percentage >= 40 ? 'Intermediate' : 'Beginner';
    const ctx = window._activeDiagnosticContext || {};
    const topic = ctx.topic || localStorage.getItem('user_topic') || 'General Knowledge';
    const currentLang = ctx.lang || localStorage.getItem('selected_language') || 'en';
    const isHi = currentLang === 'hi';

    // Persist scores & completed topic context to sessionStorage & localStorage
    sessionStorage.setItem('assessment_completed', 'true');
    sessionStorage.setItem('assessment_completed_topic', topic);
    sessionStorage.setItem('kp_competency', JSON.stringify(competencies));
    localStorage.setItem('assessment_completed', 'true');
    localStorage.setItem('assessment_completed_topic', topic);
    localStorage.setItem('user_topic', topic);
    localStorage.setItem('kp_competency', JSON.stringify(competencies));
    localStorage.setItem('diagnostic_score', percentage);
    localStorage.setItem('skill_level', skillLevel);
    localStorage.setItem('diagnostic_weaknesses', JSON.stringify(weaknesses));
    localStorage.setItem('diagnostic_competencies', JSON.stringify(competencies));
    localStorage.setItem('diagnostic_completed', 'true');

    // Show "Generating pathway…" indicator
    if (typeof Swal !== 'undefined') {
        Swal.fire({
            title: isHi ? 'AI आपका मार्ग तैयार कर रहा है…' : 'AI is generating your pathway…',
            html: isHi ? '<p class="text-muted">प्रज्ञा एआई आपकी लक्षित शिक्षण यात्रा तैयार कर रहा है...</p>' : '<p class="text-muted">Pragya AI is mapping your targeted learning pathway...</p>',
            allowOutsideClick: false,
            didOpen: () => Swal.showLoading()
        });
    }

    // Fetch AI-generated pathway from backend & sync real officer telemetry
    const sessionUser = (typeof getUserSession === 'function') ? getUserSession() : {};
    let pathway = _defaultPathway(topic);
    try {
        const resp = await fetch(`${BACKEND}/submit_diagnostic`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                topic,
                skill_level: skillLevel,
                weak_tags: weaknesses,
                score: percentage,
                lang: currentLang,
                officer_name: sessionUser.fullName || sessionUser.name || 'Learner',
                officer_id: sessionUser.id || null,
                department: sessionUser.department || topic,
                answers: questions.map((q, i) => ({
                    id: q.id,
                    selected: (document.querySelector(`input[name="question_${i}"]:checked`) || {}).value || ''
                }))
            }),
            signal: AbortSignal.timeout(20000)
        });
        if (resp.ok) {
            const data = await resp.json();
            pathway = _normalizePathway(data && data.pathway, topic);
        }
    } catch (err) {
        console.warn('[submitDiagnostic] Pathway fetch failed or timed out — using fallback:', err.message);
    } finally {
        const serializedPathway = JSON.stringify(pathway);
        try {
            localStorage.setItem('active_course_pathway', serializedPathway);
            sessionStorage.setItem('active_course_pathway', serializedPathway);
        } catch (_) { }
        if (typeof Swal !== 'undefined') Swal.close();
        const ls = document.getElementById('loadingState');
        if (ls) ls.style.display = 'none';
        const lm = document.getElementById('loadingModal');
        if (lm) lm.classList.add('hidden');
    }

    localStorage.setItem('karmayogi_assessment', JSON.stringify({
        score: percentage,
        level: skillLevel,
        areasForImprovement: weaknesses,
        competencies: competencies
    }));

    const quizContainer = document.getElementById('quizContainer');
    if (quizContainer) {
        const levelLabel = isHi ? (skillLevel === 'Advanced' ? 'उन्नत' : skillLevel === 'Intermediate' ? 'मध्यम' : 'शुरुआती') : skillLevel;
        const areasTitle = isHi ? 'सुधार हेतु प्रमुख क्षेत्र:' : 'Areas for Improvement:';
        const noGapsMsg = isHi ? 'उत्कृष्ट! कोई बड़ा अंतर नहीं पाया गया।' : 'Excellent! No major gaps detected.';
        const btnText = isHi ? 'मेरी शिक्षण यात्रा देखें' : 'View My Learning Pathway';

        quizContainer.innerHTML = `
            <div class="card text-center shadow-sm p-5 border-0">
                <i class="fa-solid fa-circle-check text-success fa-4x mb-3"></i>
                <h2 class="fw-bold text-success mb-0">${percentage}%</h2>
                <p class="fs-5 mt-2">${isHi ? 'आपका स्तर:' : 'Your Level:'} <strong>${levelLabel}</strong></p>
                <hr class="my-4">
                <div class="text-start mx-auto" style="max-width: 400px;">
                    <p class="fs-5 fw-semibold mb-2">${areasTitle}</p>
                    <ul class="mb-4">
                        ${weaknesses.slice(0, 4).map(w => `<li>${_safeQuizHtml(w)}</li>`).join('') || `<li>${noGapsMsg}</li>`}
                    </ul>
                </div>
                <div class="mt-2">
                    <button id="viewPathwayBtn" class="btn btn-primary btn-lg">
                        <i class="fa-solid fa-route me-2"></i>View My Study Hub & Pathway &rarr;
                    </button>
                </div>
            </div>
        `;

        const viewBtn = document.getElementById('viewPathwayBtn');
        if (viewBtn) {
            viewBtn.onclick = () => {
                window.location.href = 'dashboard.html';
            };
        }
    }
};

// ─── Dashboard: Course Pathway ────────────────────────────────────────────────
window.renderCoursePathway = function () {
    const container = document.getElementById('pathwayCards');
    if (!container) return;

    const topic = localStorage.getItem('user_topic') || 'Core Governance & Data Foundations';
    let rawStored = null;
    try {
        rawStored = localStorage.getItem('active_course_pathway') || sessionStorage.getItem('active_course_pathway');
    } catch (_) { }

    const pathway = _normalizePathway(rawStored, topic);
    try {
        const serialized = JSON.stringify(pathway);
        localStorage.setItem('active_course_pathway', serialized);
        sessionStorage.setItem('active_course_pathway', serialized);
    } catch (_) { }

    container.innerHTML = pathway.map((course, index) => {
        const isCompleted = course.status === 'Completed';
        const isActive = course.status === 'In Progress';
        const url = `https://igotkarmayogi.gov.in/search?q=${encodeURIComponent(course.title)}`;

        let btn = '';
        const safeCourseAttr = _safeQuizHtml(course.title || '');
        if (isCompleted) {
            btn = `
                <div class="d-flex gap-2 mt-2 flex-wrap align-items-center">
                    <button class="btn btn-primary btn-sm"
                            data-course-title="${safeCourseAttr}"
                            onclick="window.openStudyAssistant(this.dataset.courseTitle)">
                        <i class="fa-solid fa-book-open me-1"></i><span data-i18n="nav_study">Review Module</span>
                    </button>
                    <a href="enroll-guide.html" class="btn btn-outline-primary btn-sm">
                        <i class="fa-solid fa-arrow-up-right-from-square me-1"></i><span data-i18n="enroll_igot">Enroll on iGOT</span>
                    </a>
                </div>`;
        } else if (isActive) {
            btn = `
                <div class="d-flex gap-2 mt-2 flex-wrap align-items-center">
                    <button class="btn btn-primary btn-sm"
                            data-course-title="${safeCourseAttr}"
                            onclick="window.openStudyAssistant(this.dataset.courseTitle)">
                        <i class="fa-solid fa-book-open me-1"></i><span data-i18n="nav_study">Study Module</span>
                    </button>
                    <a href="enroll-guide.html" class="btn btn-outline-primary btn-sm">
                        <i class="fa-solid fa-arrow-up-right-from-square me-1"></i><span data-i18n="enroll_igot">Enroll on iGOT</span>
                    </a>
                    <button class="btn btn-sm btn-outline-success" onclick="window.markCourseCompleted(${index})">
                        <i class="fa-solid fa-circle-check me-1"></i>Mark as Done
                    </button>
                </div>`;
        } else {
            btn = `
                <button class="btn btn-secondary btn-sm mt-2" disabled>
                    <i class="fa-solid fa-lock me-1"></i>Locked
                </button>`;
        }

        const statusBadge = isCompleted
            ? `<span class="badge bg-success ms-2"><i class="fa-solid fa-check me-1"></i>Completed</span>`
            : (isActive
                ? `<span class="badge bg-primary ms-2">In Progress</span>`
                : `<span class="badge bg-light text-secondary border ms-2"><i class="fa-solid fa-lock me-1"></i>Locked</span>`);

        return `
        <div class="p-3 border rounded bg-white shadow-sm">
            <div class="d-flex justify-content-between align-items-start">
                <div>
                    <span class="badge ${course.badge || (isCompleted ? 'bg-success' : (isActive ? 'bg-primary' : 'bg-secondary'))} mb-1">${_safeQuizHtml(course.tier || '')}</span>
                    <h6 class="mb-1 fw-semibold">${_safeQuizHtml(course.title || '')}</h6>
                    <small class="text-muted">
                        <span class="badge bg-light text-dark border me-1">
                            <i class="fa-solid fa-building me-1"></i>${_safeQuizHtml(course.provider || 'iGOT Karmayogi')}
                        </span>
                        <i class="fa-regular fa-clock me-1"></i>${_safeQuizHtml(course.duration || '—')}
                    </small>
                </div>
                ${statusBadge}
            </div>
            ${btn}
        </div>`;
    }).join('');
};

window.markCourseCompleted = function (idx) {
    const topic = localStorage.getItem('user_topic') || 'Core Governance & Data Foundations';
    let rawStored = null;
    try {
        rawStored = localStorage.getItem('active_course_pathway') || sessionStorage.getItem('active_course_pathway');
    } catch (_) { }
    const pathway = _normalizePathway(rawStored, topic);
    if (!pathway[idx]) return;

    // Mark current course completed
    pathway[idx].status = 'Completed';
    pathway[idx].badge = 'bg-success';

    // Unlock next step if available
    if (idx + 1 < pathway.length) {
        pathway[idx + 1].status = 'In Progress';
        pathway[idx + 1].badge = 'bg-primary';
    }

    try {
        const serialized = JSON.stringify(pathway);
        localStorage.setItem('active_course_pathway', serialized);
        sessionStorage.setItem('active_course_pathway', serialized);
    } catch (_) { }
    window.renderCoursePathway();

    if (typeof Swal !== 'undefined') {
        const nextTitle = idx + 1 < pathway.length ? pathway[idx + 1].title : null;
        Swal.fire({
            icon: 'success',
            title: 'Module Completed!',
            text: nextTitle ? `Next module "${nextTitle}" is now unlocked.` : 'Congratulations! You have completed all prescribed iGOT modules for this pathway.',
            confirmButtonColor: '#0A192F'
        });
    }
};

// ─── Dashboard: Language Toggle ───────────────────────────────────────────────
const GLOBAL_TRANSLATOR = {
    en: {
        welcome: 'Welcome',
        dashboard: 'Dashboard',
        logout: 'Logout',
        competency_profile: 'Competency Profile',
        recommended_courses: 'Targeted iGOT Karmayogi Courses',
        nav_dashboard: 'Dashboard',
        nav_assessment: 'Diagnostic Quiz',
        nav_skillgap: 'Skill Gap Analysis',
        nav_study: 'Study Module',
        nav_hub: 'Document Intelligence & Knowledge Hub',
        nav_profile: 'Officer Profile',
        nav_admin: 'Admin Hub',
        enroll_igot: 'Enroll on iGOT',
        diagnostic_assessment_title: 'Adaptive Diagnostic Assessment',
        diagnostic_assessment_desc: '10 Calibrated Questions to Map Your Competencies',
        generating_quiz: 'AI is generating your adaptive 10-question diagnostic assessment...',
        skill_gap_analysis: 'Skill Gap Analysis',
        micro_competency_breakdown: 'Micro-Competency Breakdown',
        custom_quiz_gen: 'Custom Quiz Generator',
        upload_manual: 'Upload Manual',
        officer_profile: 'Officer Profile',
        workforce_intel: 'Workforce Intelligence Hub',
        igot_enrollment: 'iGOT Karmayogi Enrollment',
        enroll_steps_title: 'Follow these 3 easy steps to enroll on iGOT'
    },
    hi: {
        welcome: 'स्वागत है',
        dashboard: 'डैशबोर्ड',
        logout: 'लॉगआउट',
        competency_profile: 'दक्षता प्रोफ़ाइल',
        recommended_courses: 'लक्षित iGOT कर्मयोगी कोर्स',
        nav_dashboard: 'डैशबोर्ड',
        nav_assessment: 'डायग्नोस्टिक क्विज़',
        nav_skillgap: 'कौशल अंतर विश्लेषण',
        nav_study: 'अध्ययन मॉड्यूल',
        nav_hub: 'दस्तावेज़ इंटेलिजेंस और नॉलेज हब',
        nav_profile: 'अधिकारी प्रोफ़ाइल',
        nav_admin: 'व्यवस्थापक हब',
        enroll_igot: 'iGOT पर नामांकन करें',
        diagnostic_assessment_title: 'अनुकूली डायग्नोस्टिक मूल्यांकन',
        diagnostic_assessment_desc: 'आपकी दक्षताओं को मैप करने के लिए 10 प्रश्न',
        generating_quiz: 'AI आपका अनुकूली 10-प्रश्न डायग्नोस्टिक मूल्यांकन उत्पन्न कर रहा है...',
        skill_gap_analysis: 'कौशल अंतर विश्लेषण',
        micro_competency_breakdown: 'सूक्ष्म-दक्षता विवरण',
        custom_quiz_gen: 'कस्टम क्विज़ जेनरेटर',
        upload_manual: 'मैनुअल अपलोड करें',
        officer_profile: 'अधिकारी प्रोफ़ाइल',
        workforce_intel: 'कार्यबल इंटेलिजेंस हब',
        igot_enrollment: 'iGOT कर्मयोगी नामांकन',
        enroll_steps_title: 'iGOT पर नामांकन करने के लिए इन 3 आसान चरणों का पालन करें'
    }
};

window.applyLanguage = function (lang) {
    const t = GLOBAL_TRANSLATOR[lang] || GLOBAL_TRANSLATOR.en;
    document.querySelectorAll('[data-i18n]').forEach(el => {
        const key = el.getAttribute('data-i18n');
        if (!t[key]) return;
        const icon = el.querySelector('i');
        if (icon) {
            const iconHtml = icon.outerHTML;
            el.innerHTML = `${iconHtml} ${t[key]}`;
        } else {
            el.textContent = t[key];
        }
    });

    const langText = document.getElementById('langText');
    if (langText) {
        langText.textContent = lang === 'hi' ? 'English / हिन्दी' : 'हिन्दी / English';
    }

    if (typeof window.renderRadarChart === 'function' && document.getElementById('competencyListContainer')) {
        window.renderRadarChart('competencyListContainer');
    }
};

window.applyTranslations = window.applyLanguage;

window.toggleLanguage = function () {
    const current = localStorage.getItem('selected_language') || 'en';
    const next = current === 'en' ? 'hi' : 'en';
    localStorage.setItem('selected_language', next);
    window.applyLanguage(next);
};

// ─── Certificate Generation ────────────────────────────────────────────────────
window.downloadAuditCertificate = function () {
    const element = document.getElementById('certificateContainer');
    if (!element) return;

    const user = getUserSession();
    const score = localStorage.getItem('diagnostic_score') || '0';
    const level = localStorage.getItem('skill_level') || 'Beginner';
    const topic = localStorage.getItem('user_topic') || 'Core Competency';

    document.getElementById('certOfficerName').textContent = user.name || 'Officer';
    document.getElementById('certTopic').textContent = topic;
    document.getElementById('certScore').textContent = `${score}%`;
    document.getElementById('certLevel').textContent = level;
    document.getElementById('certDate').textContent = new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
    document.getElementById('certId').textContent = 'KP-' + Math.random().toString(36).substr(2, 9).toUpperCase();

    // Populate gaps
    const gaps = JSON.parse(localStorage.getItem('diagnostic_weaknesses') || '[]');
    const gapsList = document.getElementById('certGapsList');
    if (gapsList) {
        gapsList.innerHTML = '';
        if (gaps && gaps.length > 0) {
            gaps.slice(0, 3).forEach(gap => {
                const li = document.createElement('li');
                li.textContent = gap;
                li.style.marginBottom = '5px';
                gapsList.appendChild(li);
            });
        } else {
            gapsList.innerHTML = '<li>No critical gaps identified. Excellent proficiency.</li>';
        }
    }

    // Populate pathway
    const pathwayRaw = localStorage.getItem('active_course_pathway') || '[]';
    let pathway = [];
    try { pathway = JSON.parse(pathwayRaw); } catch (e) { pathway = []; }
    if (typeof pathway === 'string') {
        try { pathway = JSON.parse(pathway); } catch (e) { pathway = []; }
    }
    const pathwayList = document.getElementById('certPathwayList');
    if (pathwayList) {
        pathwayList.innerHTML = '';
        if (pathway && pathway.length > 0) {
            pathway.slice(0, 3).forEach(course => {
                const li = document.createElement('li');
                const titleText = _escapeHtml((course && course.title) || course || '');
                const providerText = (course && course.provider) ? ` (${_escapeHtml(course.provider)})` : '';
                li.innerHTML = `<strong>${titleText}</strong>${providerText}`;
                li.style.marginBottom = '8px';
                pathwayList.appendChild(li);
            });
        } else {
            pathwayList.innerHTML = '<li>Standard Core Curriculum Prescribed.</li>';
        }
    }

    if (typeof html2pdf !== 'function') {
        if (typeof Swal !== 'undefined') {
            Swal.fire({ icon: 'warning', title: 'PDF Library Unavailable', text: 'Certificate generator is still loading or blocked offline. Please retry shortly.' });
        } else {
            alert('PDF generator library is currently unavailable.');
        }
        return;
    }

    element.style.opacity = '1';
    element.style.zIndex = '9999';

    const opt = {
        margin: 10,
        filename: `Karmayogi_Competency_Certificate_${(user.name || 'Officer').replace(/\s+/g, '_')}.pdf`,
        image: { type: 'jpeg', quality: 0.98 },
        html2canvas: { scale: 2, useCORS: true, scrollY: 0 },
        jsPDF: { unit: 'mm', format: 'a4', orientation: 'portrait' }
    };

    try {
        Promise.resolve(html2pdf().set(opt).from(element).save())
            .catch((err) => {
                console.warn('[downloadAuditCertificate] PDF export failed:', err);
            })
            .finally(() => {
                element.style.opacity = '0';
                element.style.zIndex = '-999';
            });
    } catch (err) {
        console.warn('[downloadAuditCertificate] PDF export error:', err);
        element.style.opacity = '0';
        element.style.zIndex = '-999';
    }
};

// ─── Study Module Refactor (study.html) ──────────────────────────────────────
window.openStudyAssistant = function (courseTitle) {
    // Navigate to dedicated study page instead of opening modal
    window.location.href = `study.html?course=${encodeURIComponent(courseTitle)}`;
};

window.initStudyPage = async function () {
    // Purge legacy v1 caches containing raw unformatted markdown/HTML
    try {
        Object.keys(localStorage).forEach((k) => {
            if (k.startsWith('study_notes_')) localStorage.removeItem(k);
        });
    } catch (_) { }

    let courseTitle = 'Core Governance & Data Foundations';
    let lang = 'en';
    const userTopic = localStorage.getItem('user_topic') || '';
    const pathway = _normalizePathway(
        localStorage.getItem('active_course_pathway') || sessionStorage.getItem('active_course_pathway'),
        userTopic || 'Core Governance & Data Foundations'
    );

    try {
        const urlParams = new URLSearchParams(window.location.search);
        const queryCourse = (urlParams.get('course') || '').trim();
        const savedStudyCourse = (localStorage.getItem('active_study_course') || sessionStorage.getItem('active_study_course') || '').trim();
        const firstPathwayTitle = (pathway[0] && pathway[0].title) ? String(pathway[0].title).trim() : '';

        if (queryCourse && queryCourse !== 'General Knowledge') {
            courseTitle = queryCourse;
        } else if (savedStudyCourse && savedStudyCourse !== 'General Knowledge') {
            courseTitle = savedStudyCourse;
        } else if (firstPathwayTitle) {
            courseTitle = firstPathwayTitle;
        } else if (userTopic.trim()) {
            courseTitle = userTopic.trim();
        } else {
            courseTitle = 'Core Governance & Data Foundations';
        }

        try {
            localStorage.setItem('active_study_course', courseTitle);
            sessionStorage.setItem('active_study_course', courseTitle);
        } catch (_) { }

        let sessionLang = '';
        try {
            sessionLang = (typeof getUserSession === 'function' && getUserSession().language) || '';
        } catch (_) { }
        lang = urlParams.get('lang') || sessionLang || localStorage.getItem('selected_language') || 'en';
    } catch (e) {
        console.error('[initStudyPage] Failed parsing query/session context:', e);
    }

    // Hydrate visible title & subtitle immediately before any async work
    const courseTitleDisplay = document.getElementById('courseTitleDisplay');
    if (courseTitleDisplay) courseTitleDisplay.textContent = courseTitle;
    const activeTopicSubtitle = document.getElementById('activeTopicSubtitle');
    if (activeTopicSubtitle) activeTopicSubtitle.textContent = `Preparing syllabus & structured notes for ${courseTitle}...`;

    // Populate Active Course Switcher <select>
    const switcher = document.getElementById('activeCourseSwitcher');
    if (switcher) {
        const optionsList = pathway.map((c, idx) => ({
            title: c.title,
            label: `Step ${c.step || idx + 1}: ${c.title}`
        }));
        if (courseTitle && !optionsList.some(o => o.title === courseTitle)) {
            optionsList.unshift({ title: courseTitle, label: `Active: ${courseTitle}` });
        }
        switcher.innerHTML = optionsList.map(o =>
            `<option value="${_escapeHtml(o.title)}">${_escapeHtml(o.label)}</option>`
        ).join('');
        switcher.value = courseTitle;
        switcher.onchange = async function () {
            const nextCourse = (this.value || '').trim();
            if (!nextCourse) return;
            try {
                localStorage.setItem('active_study_course', nextCourse);
                sessionStorage.setItem('active_study_course', nextCourse);
                const nextUrl = new URL(window.location.href);
                nextUrl.searchParams.set('course', nextCourse);
                window.history.replaceState({}, '', nextUrl.toString());
            } catch (_) { }
            if (courseTitleDisplay) courseTitleDisplay.textContent = nextCourse;
            if (activeTopicSubtitle) activeTopicSubtitle.textContent = `Preparing syllabus & structured notes for ${nextCourse}...`;
            try {
                await window.PragyaTopicEngine.init({
                    courseTitle: nextCourse,
                    topics: null,
                    pdfText: '',
                    language: lang,
                    mode: 'study'
                });
            } catch (switchErr) {
                console.error('[activeCourseSwitcher] Failed to switch course:', switchErr);
            }
        };
    }

    try {
        await window.PragyaTopicEngine.init({
            courseTitle,
            topics: null,
            pdfText: '',
            language: lang,
            mode: 'study'
        });
    } catch (initErr) {
        console.error('[initStudyPage] Topic engine initialization error:', initErr);
        const notesEl = document.getElementById('studyNotesContainer');
        if (notesEl) {
            const fallback = _getLocalFallbackNotes(courseTitle, lang);
            notesEl.innerHTML = `<div class="alert alert-info mb-3">Fast offline fallback loaded cleanly.</div>` + _formatNotes(fallback);
        }
    }
};

function _escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = (str || '').toString();
    return div.innerHTML;
}

function _normalizeMarkdownTables(rawMd) {
    let text = (rawMd || '').toString().replace(/\r\n/g, '\n').trim();
    if (!text) return '';

    // Ensure blank lines and line-split joined rows ONLY on confirmed table lines outside fenced code blocks
    const lines = text.split('\n');
    const out = [];
    let inFence = false;
    const isTableLine = (ln) => {
        const t = ln.trim();
        return t.startsWith('|') && t.indexOf('|', 1) !== -1;
    };

    for (let i = 0; i < lines.length; i++) {
        let line = lines[i];
        const trimmed = line.trim();
        if (trimmed.startsWith('```') || trimmed.startsWith('~~~')) {
            inFence = !inFence;
            out.push(line);
            continue;
        }
        if (!inFence && isTableLine(line)) {
            line = line.replace(/\|\|\s*(?=[A-Za-z0-9\u0900-\u097F*`<["'-])/g, '|\n|');
            if (out.length > 0 && out[out.length - 1].trim() !== '' && !isTableLine(out[out.length - 1])) {
                out.push('');
            }
            out.push(line);
            const nextLine = i + 1 < lines.length ? lines[i + 1] : '';
            if (nextLine.trim() !== '' && !isTableLine(nextLine)) {
                out.push('');
            }
        } else {
            out.push(line);
        }
    }
    return out.join('\n');
}

function _sanitizeMarkdownHtml(html) {
    const template = document.createElement('template');
    template.innerHTML = html || '';
    const blockedTags = new Set(['SCRIPT', 'IFRAME', 'OBJECT', 'EMBED', 'STYLE', 'LINK', 'META', 'BASE', 'FORM']);

    const sanitizeNode = (parent) => {
        Array.from(parent.children).forEach((el) => {
            if (blockedTags.has(el.tagName)) {
                el.remove();
                return;
            }
            Array.from(el.attributes).forEach((attr) => {
                const name = attr.name.toLowerCase();
                const valNormalized = (attr.value || '').replace(/[\u0000-\u0020\s]+/g, '').toLowerCase();
                if (name.startsWith('on')) {
                    el.removeAttribute(attr.name);
                } else if (
                    (name === 'href' || name === 'src' || name === 'xlink:href') &&
                    (valNormalized.startsWith('javascript:') || valNormalized.startsWith('vbscript:') || valNormalized.startsWith('data:text/html'))
                ) {
                    el.removeAttribute(attr.name);
                }
            });
            sanitizeNode(el);
        });
    };
    sanitizeNode(template.content);

    // Wrap tables in responsive scroll container
    template.content.querySelectorAll('table').forEach((table) => {
        if (table.parentElement && table.parentElement.classList.contains('table-responsive')) return;
        const wrapper = document.createElement('div');
        wrapper.className = 'table-responsive';
        table.parentNode.insertBefore(wrapper, table);
        wrapper.appendChild(table);
    });

    return template.innerHTML;
}

window.renderFormattedMarkdown = function (markdownText) {
    const raw = _normalizeMarkdownTables(markdownText);
    if (!raw) return '';

    if (typeof marked !== 'undefined') {
        const parseFn = typeof marked.parse === 'function' ? marked.parse : (typeof marked === 'function' ? marked : null);
        if (parseFn) {
            const parsed = parseFn(raw, { gfm: true, breaks: true });
            return _sanitizeMarkdownHtml(parsed);
        }
    }

    return `<p>${_escapeHtml(raw).replace(/\n\n+/g, '</p><p>').replace(/\n/g, '<br>')}</p>`;
};

function _formatNotes(material) {
    if (typeof material === 'string') {
        return `<div class="study-markdown-body mb-3">${window.renderFormattedMarkdown(material)}</div>`;
    }
    const notesHtml = window.renderFormattedMarkdown((material && material.notes) || '');
    const exHtml = window.renderFormattedMarkdown((material && material.practical_examples) || '');

    return `
            <div class="study-markdown-body mb-4">${notesHtml}</div>
            ${exHtml ? `<hr><h5 class="fw-bold mt-4 mb-3"><i class="fa-solid fa-lightbulb me-2 text-warning"></i>Practical Frameworks & Examples</h5><div class="study-markdown-body mb-3">${exHtml}</div>` : ''}`;
}

function _renderStudyNotes(htmlContent) {
    // Save to global state so it can be passed to MCQ generator if no PDF is uploaded
    window._activeStudyNotes = htmlContent.replace(/<[^>]+>/g, ' ');
    const container = document.getElementById('studyNotesContainer');
    if (container) container.innerHTML = htmlContent;
}

function _getLocalFallbackNotes(courseTitle, lang) {
    const isHi = lang === 'hi';
    if (isHi) {
        return {
            notes: `## 1. ${courseTitle} का कार्यकारी अवलोकन एवं आधारभूत अधिदेश
### 1.1 मिशन कर्मयोगी और सांख्यिकी मंत्रालय (MoSPI) के साथ रणनीतिक संरेखण
**${courseTitle}** की दक्षता क्षमता भारत के डिजिटल सार्वजनिक बुनियादी ढांचे और आधिकारिक सांख्यिकीय प्रणाली के अंतर्गत एक आधारशिला का प्रतिनिधित्व करती है। सिविल सेवा क्षमता निर्माण के राष्ट्रीय कार्यक्रम (NPCSCB) के अनुरूप, यह पाठ्यक्रम अधिकारियों और प्रशासनिक प्रमुखों को 21वीं सदी के साक्ष्य-आधारित नीति निर्माण के लिए आवश्यक संस्थागत ज्ञान, कठोरता और विश्लेषणात्मक दक्षता से लैस करता है।

### 1.2 संस्थागत शासन एवं नीतिगत अधिदेश
सांख्यिकी और कार्यक्रम कार्यान्वयन मंत्रालय (MoSPI) और राष्ट्रीय सांख्यिकी प्रणाली प्रशिक्षण अकादमी (NSSTA) के मार्गदर्शन में, ${courseTitle} में निपुणता यह सुनिश्चित करती है कि सार्वजनिक डेटा संग्रह, एल्गोरिदमिक संचालन और प्रशासनिक कार्यप्रणाली पारदर्शिता, वैज्ञानिक वैधता और संवैधानिक शासन के सख्त मानकों का पालन करें।

## 2. मुख्य सैद्धांतिक रूपरेखा, वर्गीकरण एवं गणितीय सूत्रीकरण
### 2.1 वैचारिक वर्गीकरण एवं मूल सिद्धांत
अपने मूल रूप में, **${courseTitle}** व्यावहारिक प्रशासनिक निष्पादन के साथ औपचारिक सैद्धांतिक आधारों को एकीकृत करता है:
- **आधारभूत सिद्धांत**: ${courseTitle} को परिभाषित करने वाले अंतर्निहित तंत्र, चर और मापदंडों की व्यापक समझ।
- **सांख्यिकीय मानक त्रुटि सूत्र**: $\\sigma_{\\bar{x}} = \\frac{\\sigma}{\\sqrt{n}}$ (जहाँ $n$ नमूना आकार और $\\sigma$ जनसंख्या विचलन है)।
- **नीतिगत अनुकूलन सूचकांक**: $F_1 = 2 \\cdot \\frac{\\text{Precision} \\cdot \\text{Recall}}{\\text{Precision} + \\text{Recall}}$।
- **प्रशासनिक हानि कार्य**: $\\mathcal{L}_{\\text{policy}} = \\sum_{i=1}^{N} w_i \\cdot (y_i - \\hat{y}_i)^2$।

## 3. कार्यान्वयन वास्तुकला एवं मानक संचालन प्रक्रियाएं (SOP)
### 3.1 एंड-टू-एंड वर्कफ़्लो और पाइपलाइन वास्तुकला
1. **प्रारंभ और कार्यक्षेत्र निर्धारण**: प्रशासनिक उद्देश्यों, विधायी जनादेशों और नीतिगत मापदंडों की पहचान।
2. **डेटा अधिग्रहण और पाइपलाइन अंतर्ग्रहण**: बहु-स्रोत डेटा संचयन, मेटाडेटा मानकीकरण और सत्यापन जांच।
3. **मुख्य प्रसंस्करण इंजन**: कम्प्यूटेशनल मॉडल, डोमेन लॉजिक और विश्लेषणात्मक परिवर्तनों को लागू करना।
4. **सत्यापन और ऑडिट सत्यापन**: मूल सत्य के विरुद्ध क्रॉस-सत्यापन, विसंगति स्कोरिंग और अखंडता सत्यापन।
5. **प्रसार और टेलीमेट्री एकीकरण**: डैशबोर्ड, प्रोग्रामेटिक एपीआई वितरण और नीतिगत ब्रीफिंग तैयार करना।

## 4. एज केस, जोखिम न्यूनीकरण एवं डेटा गुणवत्ता आश्वासन
### 4.1 विफलता मोड और विसंगतियों का पूर्वानुमान
- **अपूर्ण या विरल इनपुट डेटा**: नियतात्मक फ़ॉलबैक इम्प्यूटेशन के माध्यम से नमूना चयन पूर्वाग्रह का समाधान।
- **विलंबता और थ्रूपुट बाधाएं**: लचीली कैशिंग और स्थानीयकृत क्लस्टर तैनात करना।
- **डेटा गुणवत्ता मूल्यांकन ढांचा (DQAF)**: स्वचालित यूनिट जांच और सहकर्मी सत्यापन।

## 5. चरण-दर-चरण व्यावहारिक सिविल गवर्नेंस केस स्टडीज
### 5.1 जिला स्तरीय रियल-टाइम टेलीमेट्री
एक पायलट जिले में, अधिकारियों ने वास्तविक समय की प्रशासनिक बाधाओं को दूर करने के लिए मानकीकृत ट्रैकिंग प्रोटोकॉल लागू किया, जिससे ऑडिट चक्र में 84% की कमी आई।

### 5.2 राष्ट्रव्यापी बहुभाषी नागरिक वितरण
अखिल भारतीय नागरिक प्रतिक्रिया को 22 अनुसूचित भाषाओं में संकलित कर साक्ष्य-आधारित बजट आवंटन सुनिश्चित किया गया।

## 6. सतत निगरानी, ऑडिट प्रोटोकॉल एवं भविष्य की तत्परता
### 6.1 संस्थागत स्मृति एवं संवैधानिक अनुपालन
क्रिप्टोग्राफ़िक ऑडिट ट्रेल्स, भूमिका-आधारित पहुँच नियंत्रण (RBAC) और स्वतंत्र ऑडिट सत्यापन का क्रियान्वयन।

### 6.2 मिशन कर्मयोगी आजीवन क्षमता निर्माण
iGOT कर्मयोगी के साथ निरंतर क्षमता निर्माण और सांख्यिकीय अधिकारियों के लिए लक्षित माइक्रो-क्रेडेंशियल्स का एकीकरण।`,
            practical_examples: `**केस स्टडी 1: MoSPI सतत विकास लक्ष्य (SDG) टेलीमेट्री ऑडिट**
अधिकारियों ने राज्य संकेतक ढांचे (SIF) को राष्ट्रीय संकेतक ढांचे (NIF) के साथ सामंजस्य स्थापित करने, 28 राज्यों में विसंगतियों को दूर करने और केंद्रीय मंत्रिमंडल के लिए स्वचालित अनुपालन सूचकांक तैयार करने हेतु ${courseTitle} प्रोटोकॉल लागू किया।

**केस स्टडी 2: प्रत्यक्ष लाभ अंतरण (DBT) रिसाव न्यूनीकरण**
${courseTitle} के एल्गोरिदमिक सत्यापन वर्कफ़्लो को लागू करते हुए, प्रशासनिक टीमों ने 42 लाख लाभार्थी रिकॉर्ड में व्यवस्थित समाधान विसंगतियों की पहचान की, जिससे पात्र नागरिकों के अधिकारों की रक्षा हुई।

**केस स्टडी 3: केंद्रीकृत सिविल सेवा प्रशिक्षण निदान और मार्ग मैपिंग**
NSSTA नोडल अधिकारियों ने iGOT कर्मयोगी पर लक्षित पाठ्यक्रमों के लिए 14,000 सांख्यिकीय अधिकारियों को मैप किया, जिससे एक ही तिमाही में कौशल अंतर में 62% की कमी आई।`
        };
    } else {
        return {
            notes: `## 1. Executive Overview & Foundational Mandate for ${courseTitle}
### 1.1 Strategic Alignment with Mission Karmayogi & MoSPI
The competency domain **${courseTitle}** represents a cornerstone capability within India's Digital Public Infrastructure and Official Statistical System. Aligned with the National Programme for Civil Services Capacity Building (NPCSCB), this curriculum equips officers, statistical investigators, and administrative leads with institutional knowledge, rigor, and analytical acumen required for 21st-century evidence-based policymaking.

### 1.2 Institutional Governance Mandate
Under the guidance of the Ministry of Statistics and Programme Implementation (MoSPI) and the National Statistical Systems Training Academy (NSSTA), mastery in ${courseTitle} ensures that public data collection, algorithmic operations, and administrative workflows adhere to strict standards of transparency, scientific validity, and constitutional governance.

## 2. Core Theoretical Frameworks, Taxonomy & Mathematical Formulations
### 2.1 Conceptual Taxonomy & Foundational Principles
At its core, **${courseTitle}** integrates formal theoretical foundations with applied civil execution:
- **Foundational Principles**: Comprehensive understanding of underlying mechanisms, variables, and parameters defining ${courseTitle}.
- **Analytical & Mathematical Formulations**:
  * Standard Error of Sample Mean: $\\sigma_{\\bar{x}} = \\frac{\\sigma}{\\sqrt{n}}$
  * Precision-Recall Harmonic Mean: $F_1 = 2 \\cdot \\frac{\\text{Precision} \\cdot \\text{Recall}}{\\text{Precision} + \\text{Recall}}$
  * Policy Utility Loss Minimization: $\\mathcal{L}_{\\text{policy}} = \\sum_{i=1}^{N} w_i \\cdot (y_i - \\hat{y}_i)^2$ (where $w_i$ denotes administrative priority weighting).
- **Taxonomic Classification**: Rigorous categorization of domain components, baseline definitions, and empirical assumptions.

### 2.2 Standardized Competency Metrics
Evaluation in this domain benchmarks against international statistical standards (UN-SDMX, OECD Governance Models) and national frameworks (National Indicator Framework - NIF, Data Quality Assessment Framework - DQAF).

## 3. Implementation Architecture & Standard Operating Procedures
### 3.1 End-to-End Workflow & Pipeline Architecture
Translating theoretical principles of ${courseTitle} into administrative delivery follows a five-stage Standard Operating Procedure (SOP):
1. **Initiation & Scope Definition**: Identifying administrative objectives, legislative mandates, and stakeholder parameters.
2. **Data Acquisition & Pipeline Ingestion**: Multi-source data harvesting, metadata standardization, and validation checks.
3. **Core Processing & Transformation Engine**: Applying computational models, domain logic, and analytical transformations.
4. **Verification & Audit Verification**: Cross-validation against ground truth, anomaly scoring, and integrity verification.
5. **Dissemination & Telemetry Integration**: Dashboards, programmatic API distribution, and policy briefing formulation.

### 3.2 Technical & Procedural Checklist
- Enforce cryptographic validation and role-based access control (RBAC) at all data touchpoints.
- Maintain immutable audit trails for every algorithmic recommendation and administrative transition.
- Ensure cross-departmental schema interoperability with iGOT Karmayogi and national data standards.

## 4. Edge Cases, Risk Mitigation & Data Quality Assurance
### 4.1 Anticipating Failure Modes & Edge Anomalies
Operational rollouts frequently encounter non-standard distributions, edge-case discrepancies, and environment bottlenecks:
- **Sparse or Incomplete Input Data**: Addressing sample selection bias and cold-start anomalies through deterministic fallback imputation.
- **Latency & Throughput Constraints**: Deploying resilient caching, asynchronous queues, and localized micro-service clusters.
- **Model Drift & Semantic Shifts**: Establishing continuous calibration routines to capture shifting demographic or macroeconomic baselines.

### 4.2 Quality Assurance Protocols (DQAF)
Systematic compliance auditing through automated unit checks, statistical boundary tests, and peer validation gates ensures zero data degradation across mission-critical civil service workflows.

## 5. Step-by-Step Practical Civil Governance Case Studies
### 5.1 District-Level Real-Time Telemetry & Resource Balancing
In a pilot district deployment, officers applied the principles of ${courseTitle} to evaluate real-time administrative reporting bottlenecks. By deploying standardized tracking protocols and stratified sampling, the administration achieved an 84% reduction in audit cycle times while maintaining 99.4% data fidelity.

### 5.2 Nationwide Multilingual Citizen Assessment & Delivery
Leveraging domain frameworks from ${courseTitle}, an inter-ministerial task force streamlined the collection and processing of pan-India citizen feedback across 22 scheduled languages, eliminating manual triage latency and driving direct evidence into budget allocations.

### 5.3 Resilient Emergency Data Synthesis & Disaster Mitigation
During high-stakes disaster response scenarios, field officers utilized the rapid deployment protocols of ${courseTitle} to aggregate disparate satellite, demographic, and logistical streams into a unified situational map, ensuring prioritized aid distribution within 120 minutes of incident trigger.

## 6. Continuous Monitoring, Audit Protocols & Future Readiness
### 6.1 Algorithmic Accountability & Institutional Governance
Establish persistent telemetry tracking, version-controlled policy iteration repositories, and cross-cadre peer review gates to preserve institutional memory and guarantee constitutional compliance in public service delivery.

### 6.2 Alignment with Mission Karmayogi Lifecycle
Integrate continuous competency evaluations with the iGOT Karmayogi lifelong learning framework, ensuring civil servants evolve in tandem with emerging national priorities and technological breakthroughs.`,
            practical_examples: `**Case Study 1: MoSPI Sustainable Development Goals (SDG) Telemetry Audit**
Officers implemented the ${courseTitle} protocol to harmonize State Indicator Frameworks (SIF) with the National Indicator Framework (NIF), reconciling discordant data points across 28 states and generating automated compliance indices for the Union Cabinet.

**Case Study 2: Direct Benefit Transfer (DBT) Leakage Minimization**
Applying algorithmic verification workflows from ${courseTitle}, administrative teams identified systemic reconciliation anomalies across 4.2 million beneficiary records, recovering misallocated resources while protecting bona fide recipient entitlements.

**Case Study 3: Centralized Civil Service Training Diagnostic & Pathway Mapping**
Using the competency mapping paradigm of ${courseTitle}, NSSTA nodal officers automatically mapped 14,000 statistical officers to targeted micro-credentials on iGOT Karmayogi, reducing skill gaps by 62% in a single financial quarter.`
        };
    }
}

// ─── Voice Tutor Logic ────────────────────────────────────────────────────────
window._ttsUtterance = null;
window._ttsSpeed = 1.0;

window.playVoiceTutor = function () {
    if (!('speechSynthesis' in window) || typeof SpeechSynthesisUtterance === 'undefined') {
        if (typeof Swal !== 'undefined') {
            Swal.fire('Notice', 'Voice synthesis is not supported in this browser.', 'info');
        }
        return;
    }
    if (!window._activeStudyNotes) {
        if (typeof Swal !== 'undefined') {
            Swal.fire('Notice', 'Please wait for the study notes to load before playing.', 'info');
        } else {
            alert('Please wait for the study notes to load before playing.');
        }
        return;
    }

    if (window.speechSynthesis.paused) {
        window.speechSynthesis.resume();
        if (window.startSoundWaveAnimation) window.startSoundWaveAnimation();
        return;
    }

    if (window.speechSynthesis.speaking) return;

    const textToSpeak = window._activeStudyNotes.replace(/[\*#_]/g, '');
    window._ttsUtterance = new SpeechSynthesisUtterance(textToSpeak);
    window._ttsUtterance.rate = window._ttsSpeed;

    const lang = localStorage.getItem('selected_language') || 'en';

    // Attempt to load Indian voices
    const voices = window.speechSynthesis.getVoices();
    let selectedVoice = null;

    if (lang === 'hi') {
        selectedVoice = voices.find(v => v.lang.includes('hi') || v.name.toLowerCase().includes('hindi'));
    } else {
        selectedVoice = voices.find(v => v.lang === 'en-IN' || v.name.includes('India')) || voices.find(v => v.lang.startsWith('en'));
    }

    if (selectedVoice) window._ttsUtterance.voice = selectedVoice;

    // Visual indicator
    const icon = document.querySelector('.audio-toolbar .fa-headphones');
    if (icon) icon.classList.add('fa-beat-fade', 'text-danger');
    if (window.startSoundWaveAnimation) window.startSoundWaveAnimation();

    window._ttsUtterance.onend = () => {
        if (icon) icon.classList.remove('fa-beat-fade', 'text-danger');
        if (window.stopSoundWaveAnimation) window.stopSoundWaveAnimation();
    };

    window._ttsUtterance.onerror = () => {
        if (icon) icon.classList.remove('fa-beat-fade', 'text-danger');
        if (window.stopSoundWaveAnimation) window.stopSoundWaveAnimation();
    };

    window.speechSynthesis.speak(window._ttsUtterance);
};

window.pauseVoiceTutor = function () {
    if (!('speechSynthesis' in window)) return;
    if (window.speechSynthesis.speaking && !window.speechSynthesis.paused) {
        window.speechSynthesis.pause();
        const icon = document.querySelector('.audio-toolbar .fa-headphones');
        if (icon) icon.classList.remove('fa-beat-fade', 'text-danger');
        if (window.stopSoundWaveAnimation) window.stopSoundWaveAnimation();
    }
};

window.stopVoiceTutor = function () {
    if (!('speechSynthesis' in window)) return;
    if (window.speechSynthesis.speaking || window.speechSynthesis.paused) {
        window.speechSynthesis.cancel();
        const icon = document.querySelector('.audio-toolbar .fa-headphones');
        if (icon) icon.classList.remove('fa-beat-fade', 'text-danger');
        if (window.stopSoundWaveAnimation) window.stopSoundWaveAnimation();
    }
};

window.changeVoiceSpeed = function (speed) {
    window._ttsSpeed = parseFloat(speed);
    if (!('speechSynthesis' in window)) return;
    if (window._ttsUtterance && window.speechSynthesis.speaking) {
        const wasPaused = window.speechSynthesis.paused;
        window.stopVoiceTutor();
        window.playVoiceTutor();
        if (wasPaused) window.pauseVoiceTutor();
    }
};


window.generateStudyMCQs = async function () {
    if (window.PragyaTopicEngine && window._pragyaTopicState && window._pragyaTopicState.topics && window._pragyaTopicState.topics.length) {
        window.PragyaTopicEngine.switchTab('quiz');
        const activeTab = document.getElementById('quiz-tab');
        if (activeTab) activeTab.scrollIntoView({ behavior: _preferredScrollBehavior(), block: 'start' });
        return;
    }
    const container = document.getElementById('mcqContainer');
    if (container) container.innerHTML = `<div class="alert alert-info">Loading active topic quiz...</div>`;
};

// ═══════════════════════════════════════════════════════════════════════════════
// ─── TOPIC-WISE PROGRESSIVE LEARNING ENGINE (Notes · Flashcards · Quiz) ──────
// ═══════════════════════════════════════════════════════════════════════════════
window.PragyaTopicEngine = (function () {
    let _keyboardBound = false;
    let _loadSeq = 0;

    function _slugify(str) {
        const s = (str || 'course').toString().trim();
        let hash = 2166136261;
        for (let i = 0; i < s.length; i++) {
            hash ^= s.charCodeAt(i);
            hash = Math.imul(hash, 16777619);
        }
        const clean = s.toLowerCase().replace(/[^a-z0-9\u0900-\u097F]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 36) || 'course';
        return `${clean}_${(hash >>> 0).toString(36)}`;
    }

    function _contentKey(sourceKey, syllabusVer, topicTitle, idx1Based, lang) {
        return `kp_topic_v2_${sourceKey}_${syllabusVer}_${idx1Based}_${_slugify(topicTitle)}_${lang}`;
    }

    function _doneKey(sourceKey, syllabusVer, lang) {
        return `kp_topic_done_v2_${sourceKey}_${syllabusVer}_${lang}`;
    }

    function _syllabusKey(sourceKey, lang) {
        return `kp_syllabus_v2_${sourceKey}_${lang}`;
    }

    function _getDoneSet(sourceKey, syllabusVer, lang) {
        try {
            const arr = JSON.parse(localStorage.getItem(_doneKey(sourceKey, syllabusVer, lang)) || '[]');
            return new Set(Array.isArray(arr) ? arr : []);
        } catch (_) {
            return new Set();
        }
    }

    function _markDone(sourceKey, syllabusVer, lang, idx1Based) {
        try {
            const set = _getDoneSet(sourceKey, syllabusVer, lang);
            set.add(idx1Based);
            localStorage.setItem(_doneKey(sourceKey, syllabusVer, lang), JSON.stringify(Array.from(set)));
        } catch (_) { }
    }

    function _buildSkeletonHTML(kind) {
        if (kind === 'pills') {
            return `
                <span class="skeleton-block skeleton-pill"></span>
                <span class="skeleton-block skeleton-pill"></span>
                <span class="skeleton-block skeleton-pill"></span>
                <span class="skeleton-block skeleton-pill"></span>
                <span class="skeleton-block skeleton-pill"></span>`;
        }
        if (kind === 'flashcards') {
            return `
                <div class="p-2">
                    <div class="d-flex justify-content-between mb-3">
                        <span class="skeleton-block" style="width:140px;height:28px;"></span>
                        <span class="skeleton-block" style="width:180px;height:20px;"></span>
                    </div>
                    <div class="skeleton-card mx-auto" style="max-width:720px;height:270px;"></div>
                </div>`;
        }
        if (kind === 'quiz') {
            return `
                <div class="p-2">
                    <div class="skeleton-card mb-3" style="height:170px;"></div>
                    <div class="skeleton-card" style="height:170px;"></div>
                </div>`;
        }
        return `
            <div class="py-2">
                <div class="skeleton-block skeleton-line mb-3" style="width:58%;height:26px;"></div>
                <div class="skeleton-block skeleton-line mb-2" style="width:94%;"></div>
                <div class="skeleton-block skeleton-line mb-2" style="width:88%;"></div>
                <div class="skeleton-block skeleton-line mb-4" style="width:76%;"></div>
                <div class="skeleton-card mb-4" style="height:130px;"></div>
                <div class="skeleton-block skeleton-line mb-2" style="width:90%;"></div>
                <div class="skeleton-block skeleton-line" style="width:65%;"></div>
            </div>`;
    }

    function _localSyllabusFallback(courseTitle, pdfText, lang) {
        const cleanTitle = (courseTitle || 'Core Competency').replace(/\.pdf$/i, '').trim();
        if (lang === 'hi') {
            return [
                { index: 1, title: `${cleanTitle}: आधारभूत सिद्धांत एवं रूपरेखा`, subtitle: 'मुख्य परिभाषाएँ और उद्देश्य', text_chunk: (pdfText || '').slice(0, 5000) },
                { index: 2, title: `${cleanTitle} की संरचना एवं प्रमुख घटक`, subtitle: 'मॉड्यूलर डिज़ाइन और नियम', text_chunk: (pdfText || '').slice(5000, 10000) },
                { index: 3, title: `कार्यान्वयन कार्यप्रणाली एवं डेटा प्रवाह`, subtitle: 'चरण-दर-चरण निष्पादन', text_chunk: (pdfText || '').slice(10000, 15000) },
                { index: 4, title: `${cleanTitle} में सुरक्षा, गुणवत्ता और मानक`, subtitle: 'सत्यापन और सीमा-मामले', text_chunk: (pdfText || '').slice(15000, 20000) },
                { index: 5, title: `व्यावहारिक अनुप्रयोग एवं केस स्टडीज़`, subtitle: 'MoSPI और iGOT उदाहरण', text_chunk: (pdfText || '').slice(20000, 25000) },
                { index: 6, title: `अनुकूलन एवं सर्वोत्तम अभ्यास`, subtitle: 'निष्पादन ऑडिट और सुधार', text_chunk: (pdfText || '').slice(25000, 30000) },
            ];
        }
        return [
            { index: 1, title: `Foundations & Core Concepts of ${cleanTitle}`, subtitle: 'Key terminology, scope, and purpose', text_chunk: (pdfText || '').slice(0, 5000) },
            { index: 2, title: `Core Syntax, Structure & Primary Elements`, subtitle: 'Building blocks and semantic patterns', text_chunk: (pdfText || '').slice(5000, 10000) },
            { index: 3, title: `Operational Workflows & Data Handling`, subtitle: 'Execution pipelines and composition', text_chunk: (pdfText || '').slice(10000, 15000) },
            { index: 4, title: `Validation, Governance & Quality Controls`, subtitle: 'Edge cases, safety, and auditing', text_chunk: (pdfText || '').slice(15000, 20000) },
            { index: 5, title: `Applied Use Cases & Real-World Patterns`, subtitle: 'Practical governance implementations', text_chunk: (pdfText || '').slice(20000, 25000) },
            { index: 6, title: `Optimization & Best Practices`, subtitle: 'Performance tuning and maintainability', text_chunk: (pdfText || '').slice(25000, 30000) },
        ];
    }

    function _localTopicContentFallback(courseTitle, topicObj, topicIdx1, totalTopics, lang) {
        const tTitle = topicObj.title || `Topic ${topicIdx1}`;
        const chunk = (topicObj.text_chunk || '').trim().slice(0, 600);
        const isHi = lang === 'hi';
        const excerptBlock = chunk ? `\n\n> **${isHi ? 'दस्तावेज़ संदर्भ' : 'Document Context Excerpt'}:** ${chunk}...\n` : '';
        const notes = isHi
            ? `## विषय ${topicIdx1}/${totalTopics}: ${tTitle}\n\n### 1. मुख्य अवधारणा एवं रूपरेखा\n**${tTitle}** (${courseTitle}) के अंतर्गत मानकीकृत संरचना, नियम और व्यावहारिक कार्यान्वयन शामिल हैं।${excerptBlock}\n\n| आयाम | मानक दृष्टिकोण | प्रभाव |\n| --- | --- | --- |\n| संरचना | स्पष्ट पदानुक्रम और सिमेंटिक्स | उच्च पठनीयता और सटीकता |\n| निष्पादन | मॉड्यूलर और सत्यापित घटक | त्रुटि में कमी और स्केलेबिलिटी |\n\n### 2. मुख्य निष्कर्ष\n- अगले विषय पर जाने से पहले फ़्लैशकार्ड (8 कार्ड) और अभ्यास क्विज़ (5 प्रश्न) पूरा करें।`
            : `## Topic ${topicIdx1} of ${totalTopics}: ${tTitle}\n\n### 1. Core Concepts & Technical Mechanics\n**${tTitle}** within **${courseTitle}** defines structured rules, execution patterns, and boundary controls for dependable implementation.${excerptBlock}\n\n### 2. Comparative Matrix\n\n| Dimension | Canonical Approach | Practical Impact |\n| --- | --- | --- |\n| Structure | Explicit semantic hierarchy and clear boundaries | Prevents parser and integration bugs |\n| Verification | Boundary checks and modular validation | Ensures deterministic reliability |\n\n### 3. Key Takeaways\n- Master **${tTitle}** independently using the 8 interactive flashcards.\n- Verify comprehension with the 5-question Topic Practice Quiz before advancing.`;

        const flashcards = [
            { front: `What is the primary focus of ${tTitle}?`, back: `Within ${courseTitle}, ${tTitle} establishes structured rules and repeatable patterns for reliable outputs.`, tag: 'Concept' },
            { front: `Why does ${tTitle} emphasize clear structure?`, back: `Explicit structure improves readability, automated validation, accessibility, and maintainability.`, tag: 'Architecture' },
            { front: `What is Step 1 when applying ${tTitle}?`, back: `Define clear inputs, boundary constraints, and expected outputs before writing implementation logic.`, tag: 'Workflow' },
            { front: `How do you avoid common pitfalls in ${tTitle}?`, back: `Test edge cases early, avoid implicit assumptions, and validate structured outputs explicitly.`, tag: 'Edge Cases' },
            { front: `What benefit does modularity bring to ${tTitle}?`, back: `Modular boundaries isolate failures and let individual topics or components be tested cleanly.`, tag: 'Design' },
            { front: `How is quality verified in ${tTitle}?`, back: `Through schema checks, peer review, and targeted scenario testing against real inputs.`, tag: 'Verification' },
            { front: `How does ${tTitle} support production scale?`, back: `Predictable conventions minimize integration friction across teams and downstream tools.`, tag: 'Scale' },
            { front: `What is the best study technique for ${tTitle}?`, back: `Combine active recall via flashcards with immediate self-testing in the topic quiz.`, tag: 'Mastery' }
        ];

        const quiz = [
            {
                question: `What is the core objective of "${tTitle}" in ${courseTitle}?`,
                options: [
                    'Applying structured conventions and predictable mechanics',
                    'Skipping validation checks in favor of ad-hoc formatting',
                    'Merging unrelated concerns into monolithic blocks',
                    'Ignoring boundary cases during execution'
                ],
                answer: 'Applying structured conventions and predictable mechanics',
                explanation: `${tTitle} centers on clean structure and reliable execution behavior.`
            },
            {
                question: `Which practice most improves maintainability when implementing "${tTitle}"?`,
                options: [
                    'Modular separation with explicit semantic rules',
                    'Undocumented hardcoded overrides',
                    'Suppressing all runtime warnings',
                    'Omitting schema verification'
                ],
                answer: 'Modular separation with explicit semantic rules',
                explanation: 'Explicit modular boundaries isolate errors and simplify ongoing changes.'
            },
            {
                question: `Why are edge-case validations critical inside "${tTitle}"?`,
                options: [
                    'They prevent silent failures from malformed inputs',
                    'They increase memory overhead without improving accuracy',
                    'They disable documentation checks',
                    'They force manual intervention on every run'
                ],
                answer: 'They prevent silent failures from malformed inputs',
                explanation: 'Early input validation catches anomalies before downstream steps fail.'
            },
            {
                question: `How does a side-by-side comparison table help when studying "${tTitle}"?`,
                options: [
                    'It contrasts patterns, syntax, and operational impact concisely',
                    'It removes technical depth from the curriculum',
                    'It replaces practical examples with placeholders',
                    'It prevents sequential progression'
                ],
                answer: 'It contrasts patterns, syntax, and operational impact concisely',
                explanation: 'Comparison tables make trade-offs immediately scannable.'
            },
            {
                question: `What is recommended before moving past "${tTitle}"?`,
                options: [
                    'Complete the 8 active-recall flashcards and 5-question topic quiz',
                    'Skip all active recall exercises',
                    'Clear completed topic progress',
                    'Ignore incorrect explanation feedback'
                ],
                answer: 'Complete the 8 active-recall flashcards and 5-question topic quiz',
                explanation: 'Validating mastery per topic reinforces retention while conserving API quota.'
            }
        ];

        return {
            course_title: courseTitle,
            topic_title: tTitle,
            topic_index: topicIdx1,
            total_topics: totalTopics,
            notes,
            notes_source: 'offline_fallback',
            flashcards,
            quiz,
            quiz_source: 'offline_fallback',
            is_client_fallback: true
        };
    }

    function _renderNextTopicFooter(preferredTab) {
        const st = window._pragyaTopicState;
        if (!st || !st.topics || !st.topics.length) return '';
        const idx = st.activeIndex;
        const total = st.topics.length;
        const hasPrev = idx > 0;
        const hasNext = idx + 1 < total;
        const nextTopicObj = hasNext ? st.topics[idx + 1] : null;
        const doneSet = _getDoneSet(st.sourceKey, st.syllabusVer, st.lang);
        const allDone = doneSet.size >= total;
        const prevBtn = `<button type="button" class="btn btn-outline-secondary btn-sm px-3" ${hasPrev ? `onclick="window.PragyaTopicEngine.prevTopic('${preferredTab}')"` : 'disabled'}>
            <i class="fa-solid fa-arrow-left me-1"></i> Previous Topic
        </button>`;

        let nextLabelPrefix = 'Next Topic';
        if (preferredTab === 'flashcards') nextLabelPrefix = 'Next Topic Flashcards';
        if (preferredTab === 'quiz') nextLabelPrefix = 'Next Topic Quiz';

        const nextBtn = hasNext
            ? `<button type="button" class="btn btn-primary px-4 fw-semibold shadow-sm" onclick="window.PragyaTopicEngine.nextTopic('${preferredTab}')">
                ${nextLabelPrefix}: ${_escapeHtml(nextTopicObj.title)} <i class="fa-solid fa-arrow-right ms-1"></i>
               </button>`
            : `<button type="button" class="btn ${allDone ? 'btn-success' : 'btn-outline-success'} px-4 fw-semibold shadow-sm" onclick="window.PragyaTopicEngine.markCurrentCompleted()">
                <i class="fa-solid fa-circle-check me-1"></i> ${allDone ? `All ${total} Topics Completed` : 'Mark Final Topic Completed'}
               </button>`;

        return `
        <div class="next-topic-cta-card">
            <div class="d-flex align-items-center gap-2 flex-wrap">
                ${prevBtn}
                ${hasNext ? `<span class="badge bg-primary-subtle text-primary border border-primary-subtle px-2 py-1"><i class="fa-solid fa-bolt me-1"></i>Generates on click · Saves AI quota</span>` : ''}
            </div>
            <div>${nextBtn}</div>
        </div>`;
    }

    function _renderStepper() {
        const st = window._pragyaTopicState;
        if (!st) return;
        const track = document.getElementById('topicStepperTrack');
        const badge = document.getElementById('topicProgressBadge');
        const subtitle = document.getElementById('activeTopicSubtitle');
        if (!track) return;

        const doneSet = _getDoneSet(st.sourceKey, st.syllabusVer, st.lang);
        const total = st.topics.length;
        if (badge) {
            badge.textContent = `Topic ${st.activeIndex + 1} of ${total} · ${doneSet.size}/${total} Completed`;
        }
        const activeObj = st.topics[st.activeIndex];
        if (subtitle && activeObj) {
            subtitle.textContent = activeObj.subtitle || activeObj.summary_hint || activeObj.title;
        }

        track.innerHTML = '';
        st.topics.forEach((t, i) => {
            const idx1 = i + 1;
            const isActive = i === st.activeIndex;
            const isDone = doneSet.has(idx1);

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = `topic-pill ${isActive ? 'active' : ''} ${isDone ? 'completed' : ''}`;
            btn.title = (t.title || `Topic ${idx1}`).toString();
            btn.addEventListener('click', () => window.PragyaTopicEngine.loadTopic(i));

            const idxSpan = document.createElement('span');
            idxSpan.className = 'topic-pill-index';
            if (isDone && !isActive) {
                idxSpan.innerHTML = '<i class="fa-solid fa-check"></i>';
            } else {
                idxSpan.textContent = String(idx1);
            }

            const titleSpan = document.createElement('span');
            titleSpan.textContent = (t.title || `Topic ${idx1}`).toString();

            btn.appendChild(idxSpan);
            btn.appendChild(titleSpan);
            track.appendChild(btn);
        });

        const activeEl = track.querySelector('.topic-pill.active');
        if (activeEl && typeof activeEl.scrollIntoView === 'function') {
            activeEl.scrollIntoView({ behavior: _preferredScrollBehavior(), inline: 'center', block: 'nearest' });
        }
    }

    function _renderNotesTab(content) {
        const container = document.getElementById('studyNotesContainer');
        if (!container) return;
        const notesHtml = window.renderFormattedMarkdown(content.notes || '');
        const footerHtml = _renderNextTopicFooter('notes');
        const statusPill = content.is_client_fallback
            ? `<div class="mb-3"><span class="badge rounded-pill bg-warning-subtle text-warning-emphasis border border-warning-subtle px-3 py-1 small"><i class="fa-solid fa-bolt me-1"></i> ${content._fallback_reason === 'timeout' ? 'Fast Offline Notes Loaded (14s Timeout Fallback)' : 'Fast Offline Notes Loaded'}</span></div>`
            : '';
        container.innerHTML = `${statusPill}<div class="study-markdown-body">${notesHtml}</div>${footerHtml}`;

        // Expose plain text cleanly to Voice Tutor & Pragya AI
        const tmp = document.createElement('div');
        tmp.innerHTML = notesHtml;
        window._activeStudyNotes = (tmp.textContent || tmp.innerText || '').trim();
    }

    function _renderFlashcardDeck() {
        const container = document.getElementById('flashcardDeckContainer');
        const st = window._pragyaTopicState;
        if (!container || !st || !st.currentContent) return;

        const cards = Array.isArray(st.currentContent.flashcards) ? st.currentContent.flashcards : [];
        if (!cards.length) {
            container.innerHTML = `<div class="alert alert-warning">No flashcards available for this topic.</div>`;
            return;
        }

        if (st.cardIdx >= cards.length) st.cardIdx = 0;
        if (st.cardIdx < 0) st.cardIdx = cards.length - 1;
        const card = cards[st.cardIdx];
        const total = cards.length;
        const masteryCount = Object.values(st.masteryMap || {}).filter(v => v === 'got_it').length;
        const cardStatus = (st.masteryMap || {})[st.cardIdx] || '';

        container.innerHTML = `
        <div class="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3">
            <div>
                <span class="badge bg-primary-subtle text-primary border border-primary-subtle px-3 py-2 fs-6">Card ${st.cardIdx + 1} of ${total}</span>
                <span class="badge bg-success-subtle text-success border border-success-subtle px-3 py-2 ms-2">${masteryCount} / ${total} Mastered</span>
            </div>
            <span class="small text-muted"><i class="fa-solid fa-keyboard me-1"></i> Click card or press <kbd>Space</kbd> to flip</span>
        </div>

        <div class="flashcard-scene mb-4" onclick="window.PragyaTopicEngine.flipCard()" role="button" tabindex="0" aria-label="Flip Flashcard">
            <div class="flashcard-card ${st.isFlipped ? 'is-flipped' : ''}" id="activeFlashcardCard">
                <div class="flashcard-face">
                    <div class="d-flex justify-content-between align-items-center">
                        <span class="badge bg-dark-subtle text-dark">${_escapeHtml(card.tag || 'Concept')}</span>
                        <span class="small text-muted fw-semibold">PROMPT · FRONT</span>
                    </div>
                    <div class="flashcard-prompt-text">${_escapeHtml(card.front)}</div>
                    <div class="text-center small text-primary fw-semibold">
                        <i class="fa-solid fa-rotate me-1"></i> Click to reveal explanation
                    </div>
                </div>
                <div class="flashcard-face flashcard-face-back">
                    <div class="d-flex justify-content-between align-items-center">
                        <span class="badge bg-primary">${_escapeHtml(card.tag || 'Answer')}</span>
                        <span class="small text-primary fw-semibold">EXPLANATION · BACK</span>
                    </div>
                    <div class="flashcard-answer-text">${_escapeHtml(card.back)}</div>
                    <div class="text-center small text-muted">
                        Rate your recall below before moving to the next card
                    </div>
                </div>
            </div>
        </div>

        <div class="d-flex justify-content-center align-items-center flex-wrap gap-2 mb-3">
            <button type="button" class="btn btn-outline-secondary btn-sm px-3" onclick="window.PragyaTopicEngine.prevCard()">
                <i class="fa-solid fa-chevron-left me-1"></i> Previous
            </button>
            <button type="button" class="btn btn-primary btn-sm px-4" onclick="window.PragyaTopicEngine.flipCard()">
                <i class="fa-solid fa-rotate me-1"></i> Flip Card
            </button>
            <button type="button" class="btn btn-outline-secondary btn-sm px-3" onclick="window.PragyaTopicEngine.nextCard()">
                Next <i class="fa-solid fa-chevron-right ms-1"></i>
            </button>
        </div>

        <div class="d-flex justify-content-center gap-2 mb-3">
            <button type="button" class="btn btn-sm ${cardStatus === 'got_it' ? 'btn-success' : 'btn-outline-success'} px-3" onclick="window.PragyaTopicEngine.markCardMastery('got_it')">
                <i class="fa-solid fa-check me-1"></i> Got It
            </button>
            <button type="button" class="btn btn-sm ${cardStatus === 'review' ? 'btn-warning' : 'btn-outline-warning'} px-3" onclick="window.PragyaTopicEngine.markCardMastery('review')">
                <i class="fa-solid fa-rotate-left me-1"></i> Review Again
            </button>
        </div>
        ${_renderNextTopicFooter('flashcards')}`;

        const fcBadge = document.getElementById('flashcardCountBadge');
        if (fcBadge) {
            fcBadge.textContent = `${total}`;
            fcBadge.classList.remove('d-none');
        }
    }

    function _renderTopicQuiz(content) {
        const container = document.getElementById('mcqContainer');
        const summary = document.getElementById('mcq_score_summary');
        if (summary) summary.classList.add('d-none');
        if (!container) return;

        const mcqs = Array.isArray(content.quiz) ? content.quiz : [];
        if (!mcqs.length) {
            container.innerHTML = `<div class="alert alert-warning">No quiz questions available for this topic.</div>`;
            return;
        }

        window._mcqState = { total: mcqs.length, answered: 0, score: 0, mcqs };
        const topicLabel = _escapeHtml(content.topic_title || 'Active Topic');
        const quizSubEl = document.getElementById('quizSourceSubtitle');
        if (quizSubEl) {
            if (content.quiz_source === 'ai') {
                quizSubEl.textContent = '5 calibrated questions synthesized from the active topic & source section.';
            } else if (content.quiz_source === 'hybrid') {
                quizSubEl.textContent = '5 questions combining AI topic synthesis with structured backup items.';
            } else {
                quizSubEl.textContent = '5 structured framework questions (offline topic fallback active).';
            }
        }

        const blocksHtml = mcqs.map((mcq, qi) => {
            const opts = Array.isArray(mcq.options) ? mcq.options : [];
            const optsHtml = opts.map((opt, oi) => `
                <button type="button"
                     class="mcq-option btn w-100 text-start p-3 border rounded mb-2 shadow-sm bg-white"
                     id="mcq_${qi}_opt_${oi}"
                     onclick="window.PragyaTopicEngine.answerQuiz(${qi}, ${oi})">
                    <div class="d-flex align-items-center">
                        <span class="badge bg-light text-dark border me-3 fs-6">${String.fromCharCode(65 + oi)}</span>
                        <span class="opt-text">${_escapeHtml(opt)}</span>
                    </div>
                </button>`).join('');

            return `
            <div class="mb-4 p-4 border rounded bg-light shadow-sm animate-fade-in" id="mcq_block_${qi}">
                <div class="d-flex justify-content-between align-items-center mb-3 flex-wrap gap-2">
                    <h5 class="fw-semibold mb-0">Q${qi + 1}. ${_escapeHtml(mcq.question)}</h5>
                    <span class="badge bg-primary-subtle text-primary border border-primary-subtle">${topicLabel} · ${qi + 1}/${mcqs.length}</span>
                </div>
                <div id="mcq_opts_${qi}">${optsHtml}</div>
                <div id="mcq_exp_${qi}" class="alert alert-info mt-3 d-none shadow-sm border-0"></div>
            </div>`;
        }).join('');

        container.innerHTML = blocksHtml + _renderNextTopicFooter('quiz');
        const qBadge = document.getElementById('quizBadge');
        if (qBadge) qBadge.classList.remove('d-none');
    }

    function _bindKeyboard() {
        if (_keyboardBound) return;
        _keyboardBound = true;
        document.addEventListener('keydown', (e) => {
            const st = window._pragyaTopicState;
            if (!st || !st.currentContent) return;
            const fcPane = document.getElementById('flashcards-pane');
            const isFcActive = fcPane && (fcPane.classList.contains('active') || fcPane.style.display === 'block');
            if (!isFcActive) return;

            const activeEl = document.activeElement;
            const tag = (activeEl && activeEl.tagName) || '';
            const isCardScene = activeEl && activeEl.classList && activeEl.classList.contains('flashcard-scene');
            if (
                tag === 'BUTTON' ||
                tag === 'A' ||
                tag === 'INPUT' ||
                tag === 'TEXTAREA' ||
                tag === 'SELECT' ||
                (activeEl && activeEl.isContentEditable)
            ) {
                return;
            }
            if (e.code === 'Space' && (isCardScene || activeEl === document.body || fcPane.contains(activeEl))) {
                e.preventDefault();
                window.PragyaTopicEngine.flipCard();
            } else if (e.code === 'ArrowRight') {
                window.PragyaTopicEngine.nextCard();
            } else if (e.code === 'ArrowLeft') {
                window.PragyaTopicEngine.prevCard();
            }
        });
    }

    let _initSeq = 0;

    async function init(opts) {
        _bindKeyboard();
        const initId = ++_initSeq;
        const courseTitle = opts.courseTitle || 'Core Competency Foundations';
        const pdfText = opts.pdfText || '';
        const lang = opts.language || localStorage.getItem('selected_language') || 'en';
        const namespace = opts.sourceNamespace || (opts.mode === 'knowledge-hub' ? 'doc' : 'course');
        const sourceIdentity = opts.sourceIdentity || courseTitle;
        const sourceKey = _slugify(`${namespace}:${sourceIdentity}`);

        let topics = Array.isArray(opts.topics) && opts.topics.length ? opts.topics : null;
        let usedOfflineSyllabus = false;

        if (!topics) {
            try {
                const cachedSyl = localStorage.getItem(_syllabusKey(sourceKey, lang));
                if (cachedSyl) {
                    const parsedSyl = JSON.parse(cachedSyl);
                    if (Array.isArray(parsedSyl) && parsedSyl.length >= 3) topics = parsedSyl;
                }
            } catch (_) { }
        }

        if (!topics) {
            const stepperTrack = document.getElementById('topicStepperTrack');
            if (stepperTrack) {
                stepperTrack.innerHTML = _buildSkeletonHTML('pills');
            }
            const controller = new AbortController();
            const tid = setTimeout(() => controller.abort(), 14000);
            try {
                const resp = await fetch(`${BACKEND}/syllabus`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ course_title: courseTitle, topic: courseTitle, pdf_text: pdfText.slice(0, 6000), language: lang }),
                    signal: controller.signal
                });
                if (resp.ok) {
                    const data = await resp.json();
                    if (Array.isArray(data.topics) && data.topics.length) {
                        topics = data.topics;
                        usedOfflineSyllabus = data.status === 'fallback';
                    }
                }
            } catch (e) {
                console.warn('[PragyaTopicEngine] Syllabus fallback engaged:', e.message);
            } finally {
                clearTimeout(tid);
            }
        }

        if (initId !== _initSeq) return;

        if (!topics || !topics.length) {
            topics = _localSyllabusFallback(courseTitle, pdfText, lang);
            usedOfflineSyllabus = true;
        }

        if (!usedOfflineSyllabus) {
            try {
                localStorage.setItem(_syllabusKey(sourceKey, lang), JSON.stringify(topics));
            } catch (_) { }
        }

        const syllabusVer = _slugify(topics.map(t => (t && t.title) || '').join('|'));

        window._pragyaTopicState = {
            courseTitle,
            sourceKey,
            syllabusVer,
            topics,
            activeIndex: 0,
            lang,
            pdfText,
            currentContent: null,
            cardIdx: 0,
            isFlipped: false,
            masteryMap: {}
        };

        await loadTopic(0, false, 'notes');
    }

    async function loadTopic(idx, forceRefresh = false, targetTab = null) {
        const st = window._pragyaTopicState;
        if (!st || !st.topics || !st.topics.length) return;

        const reqId = ++_loadSeq;
        const safeIdx = Math.max(0, Math.min(idx, st.topics.length - 1));
        st.activeIndex = safeIdx;
        st.currentContent = null;
        st.cardIdx = 0;
        st.isFlipped = false;
        st.masteryMap = {};
        window._activeStudyNotes = '';
        window._mcqState = null;

        const oldSummary = document.getElementById('mcq_score_summary');
        if (oldSummary) oldSummary.classList.add('d-none');
        const oldQuizBadge = document.getElementById('quizBadge');
        if (oldQuizBadge) oldQuizBadge.classList.add('d-none');
        const oldFcBadge = document.getElementById('flashcardCountBadge');
        if (oldFcBadge) oldFcBadge.classList.add('d-none');

        if (typeof window.stopVoiceTutor === 'function') window.stopVoiceTutor();
        _renderStepper();
        if (targetTab) switchTab(targetTab);

        const topicObj = st.topics[safeIdx];
        const idx1 = safeIdx + 1;
        const total = st.topics.length;
        const cKey = _contentKey(st.sourceKey, st.syllabusVer, topicObj.title, idx1, st.lang);

        let content = null;
        let timedOut = false;
        if (!forceRefresh) {
            try {
                const rawCached = localStorage.getItem(cKey);
                if (rawCached) {
                    const parsed = JSON.parse(rawCached);
                    if (parsed && !parsed.is_client_fallback && parsed.notes && Array.isArray(parsed.flashcards) && Array.isArray(parsed.quiz)) {
                        content = parsed;
                    }
                }
            } catch (_) { }
        }

        if (!content) {
            const notesEl = document.getElementById('studyNotesContainer');
            const fcEl = document.getElementById('flashcardDeckContainer');
            const quizEl = document.getElementById('mcqContainer');
            if (notesEl) notesEl.innerHTML = _buildSkeletonHTML('notes');
            if (fcEl) fcEl.innerHTML = _buildSkeletonHTML('flashcards');
            if (quizEl) quizEl.innerHTML = _buildSkeletonHTML('quiz');

            const controller = new AbortController();
            const tid = setTimeout(() => controller.abort(), 14000);
            try {
                const resp = await fetch(`${BACKEND}/topic_content`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        course_title: st.courseTitle,
                        topic_title: topicObj.title,
                        topic_index: idx1,
                        total_topics: total,
                        pdf_chunk: (topicObj.text_chunk || st.pdfText.slice(safeIdx * 4500, (safeIdx + 1) * 4500) || '').slice(0, 6000),
                        language: st.lang,
                        mode: 'all'
                    }),
                    signal: controller.signal
                });
                if (resp.ok) {
                    const data = await resp.json();
                    if (data && data.notes) content = data;
                }
            } catch (e) {
                timedOut = e && e.name === 'AbortError';
                console.warn('[PragyaTopicEngine] Topic fetch fallback engaged:', e.message);
            } finally {
                clearTimeout(tid);
            }
        }

        // Ignore superseded request before mutating cache or UI
        if (reqId !== _loadSeq || window._pragyaTopicState !== st) return;

        const fallbackContent = _localTopicContentFallback(st.courseTitle, topicObj, idx1, total, st.lang);
        if (!content) {
            content = fallbackContent;
            content._fallback_reason = timedOut ? 'timeout' : 'offline';
        } else {
            if (!Array.isArray(content.flashcards) || content.flashcards.length === 0) {
                content.flashcards = fallbackContent.flashcards;
            }
            if (!Array.isArray(content.quiz) || content.quiz.length === 0) {
                content.quiz = fallbackContent.quiz;
                content.quiz_source = 'offline_fallback';
            }
        }

        if (!content.is_client_fallback) {
            try {
                localStorage.setItem(cKey, JSON.stringify(content));
            } catch (_) { }
        }

        st.currentContent = content;
        _renderStepper();
        _renderNotesTab(content);
        _renderFlashcardDeck();
        _renderTopicQuiz(content);
    }

    function switchTab(tab) {
        const tabs = ['notes', 'flashcards', 'quiz'];
        tabs.forEach((t) => {
            const btn = document.getElementById(`${t}-tab`);
            const pane = document.getElementById(`${t}-pane`);
            const active = t === tab;
            if (btn) {
                btn.classList.toggle('active', active);
                btn.setAttribute('aria-selected', active ? 'true' : 'false');
            }
            if (pane) {
                pane.classList.toggle('show', active);
                pane.classList.toggle('active', active);
                pane.style.setProperty('display', active ? 'block' : 'none', 'important');
            }
        });
    }

    function nextTopic(preferredTab = 'notes') {
        const st = window._pragyaTopicState;
        if (!st) return;
        _markDone(st.sourceKey, st.syllabusVer, st.lang, st.activeIndex + 1);
        if (st.activeIndex + 1 < st.topics.length) {
            loadTopic(st.activeIndex + 1, false, preferredTab);
            window.scrollTo({ top: 0, behavior: _preferredScrollBehavior() });
        }
    }

    function prevTopic(preferredTab = 'notes') {
        const st = window._pragyaTopicState;
        if (!st || st.activeIndex <= 0) return;
        loadTopic(st.activeIndex - 1, false, preferredTab);
        window.scrollTo({ top: 0, behavior: _preferredScrollBehavior() });
    }

    function markCurrentCompleted() {
        const st = window._pragyaTopicState;
        if (!st) return;
        _markDone(st.sourceKey, st.syllabusVer, st.lang, st.activeIndex + 1);
        const doneSet = _getDoneSet(st.sourceKey, st.syllabusVer, st.lang);
        _renderStepper();
        const allDone = doneSet.size >= st.topics.length;
        if (typeof Swal !== 'undefined') {
            if (allDone) {
                Swal.fire('Completed!', `You finished all ${st.topics.length} topics in ${st.courseTitle}.`, 'success');
            } else {
                Swal.fire('Topic Saved', `Marked Topic ${st.activeIndex + 1} complete (${doneSet.size}/${st.topics.length} done).`, 'info');
            }
        }
    }

    function flipCard() {
        const st = window._pragyaTopicState;
        if (!st || !st.currentContent) return;
        st.isFlipped = !st.isFlipped;
        const cardEl = document.getElementById('activeFlashcardCard');
        if (cardEl) cardEl.classList.toggle('is-flipped', st.isFlipped);
    }

    function nextCard() {
        const st = window._pragyaTopicState;
        if (!st || !st.currentContent) return;
        const total = (st.currentContent.flashcards || []).length || 1;
        st.cardIdx = (st.cardIdx + 1) % total;
        st.isFlipped = false;
        _renderFlashcardDeck();
    }

    function prevCard() {
        const st = window._pragyaTopicState;
        if (!st || !st.currentContent) return;
        const total = (st.currentContent.flashcards || []).length || 1;
        st.cardIdx = (st.cardIdx - 1 + total) % total;
        st.isFlipped = false;
        _renderFlashcardDeck();
    }

    function markCardMastery(status) {
        const st = window._pragyaTopicState;
        if (!st || !st.currentContent) return;
        st.masteryMap[st.cardIdx] = status;
        const cards = st.currentContent.flashcards || [];
        const masteredCount = Object.values(st.masteryMap).filter(v => v === 'got_it').length;
        if (cards.length > 0 && masteredCount >= cards.length) {
            _markDone(st.sourceKey, st.syllabusVer, st.lang, st.activeIndex + 1);
            _renderStepper();
        }
        const total = cards.length || 1;
        if (st.cardIdx + 1 < total) {
            st.cardIdx += 1;
            st.isFlipped = false;
        }
        _renderFlashcardDeck();
    }

    function answerQuiz(qi, oi) {
        const st = window._pragyaTopicState;
        const optsContainer = document.getElementById(`mcq_opts_${qi}`);
        if (!optsContainer || optsContainer.dataset.answered || !st || !st.currentContent || !window._mcqState) return;
        optsContainer.dataset.answered = '1';

        const mcq = st.currentContent.quiz[qi];
        if (!mcq) return;
        const opts = Array.isArray(mcq.options) ? mcq.options : [];
        const cleanCor = (mcq.correct_option || mcq.answer || '').toString().trim().toLowerCase();
        const correctIdx = opts.findIndex(o => (o || '').toString().trim().toLowerCase() === cleanCor);
        const isCorrect = correctIdx !== -1 && oi === correctIdx;

        if (isCorrect) window._mcqState.score += 1;
        window._mcqState.answered += 1;

        optsContainer.querySelectorAll('.mcq-option').forEach((el, elIdx) => {
            el.disabled = true;
            if (elIdx === correctIdx) {
                el.classList.remove('bg-white');
                el.classList.add('bg-success', 'text-white', 'border-success', 'fw-bold');
                el.insertAdjacentHTML('beforeend', ' <i class="fa-solid fa-circle-check float-end fs-5 mt-1"></i>');
            } else if (elIdx === oi && !isCorrect) {
                el.classList.remove('bg-white');
                el.classList.add('bg-danger', 'text-white', 'border-danger');
                el.insertAdjacentHTML('beforeend', ' <i class="fa-solid fa-circle-xmark float-end fs-5 mt-1"></i>');
            }
        });

        const expBox = document.getElementById(`mcq_exp_${qi}`);
        if (expBox) {
            expBox.classList.remove('d-none');
            expBox.innerHTML = `<i class="fa-solid fa-circle-info me-2 fs-5 float-start text-primary"></i>
                                <div><strong>Explanation:</strong><br>${_escapeHtml(mcq.explanation || 'Grounded in topic notes.')}</div>`;
        }

        if (window._mcqState.answered === window._mcqState.total) {
            _markDone(st.sourceKey, st.syllabusVer, st.lang, st.activeIndex + 1);
            _renderStepper();
            const summary = document.getElementById('mcq_score_summary');
            if (summary) {
                summary.classList.remove('d-none');
                const pct = Math.round((window._mcqState.score / window._mcqState.total) * 100);
                const msg = pct >= 70 ? 'Strong mastery of this topic!' : 'Review the topic flashcards and retake.';
                const hasNext = st.activeIndex + 1 < st.topics.length;
                const nextTitle = hasNext ? _escapeHtml(st.topics[st.activeIndex + 1].title) : '';
                summary.innerHTML = `
                    <div class="py-2">
                        <i class="fa-solid fa-trophy text-warning fa-2x mb-2"></i>
                        <h4 class="fw-bold mb-1">Topic ${st.activeIndex + 1} Quiz Complete!</h4>
                        <p class="fs-5 fw-semibold text-primary mb-2">Score: ${window._mcqState.score} / ${window._mcqState.total} (${pct}%)</p>
                        <p class="text-muted small mb-3">${msg}</p>
                        <div class="d-flex justify-content-center gap-2 flex-wrap">
                            <button type="button" class="btn btn-outline-primary btn-sm px-3" onclick="window.PragyaTopicEngine.retakeQuiz()">
                                <i class="fa-solid fa-rotate-right me-1"></i> Retake Topic Quiz
                            </button>
                            ${hasNext ? `<button type="button" class="btn btn-primary btn-sm px-3" onclick="window.PragyaTopicEngine.nextTopic('quiz')">
                                Next Topic Quiz: ${nextTitle} <i class="fa-solid fa-arrow-right ms-1"></i>
                            </button>` : ''}
                        </div>
                    </div>`;
                summary.scrollIntoView({ behavior: _preferredScrollBehavior(), block: 'center' });
            }
        }
    }

    function retakeQuiz() {
        const st = window._pragyaTopicState;
        if (st && st.currentContent) _renderTopicQuiz(st.currentContent);
    }

    return {
        init,
        loadTopic,
        switchTab,
        nextTopic,
        prevTopic,
        markCurrentCompleted,
        flipCard,
        nextCard,
        prevCard,
        markCardMastery,
        answerQuiz,
        retakeQuiz
    };
})();

// ─── Helpers ──────────────────────────────────────────────────────────────────
function _normalizePathway(rawPathway, topic) {
    const targetTopic = (topic && String(topic).trim()) || localStorage.getItem('user_topic') || 'Core Governance & Data Foundations';
    const defaults = _defaultPathway(targetTopic);
    let parsed = rawPathway;
    if (typeof rawPathway === 'string' && rawPathway.trim()) {
        try {
            parsed = JSON.parse(rawPathway);
        } catch (_) {
            parsed = null;
        }
    }
    if (!Array.isArray(parsed) || parsed.length === 0) {
        return defaults;
    }

    const normalized = [];
    for (let i = 0; i < 3; i++) {
        const src = parsed[i];
        const def = defaults[i];
        if (src && typeof src === 'object' && (src.title || src.name)) {
            const status = src.status || (i === 0 ? 'In Progress' : 'Locked');
            normalized.push({
                step: src.step || (i + 1),
                tier: src.tier || src.difficulty || def.tier,
                title: String(src.title || src.name),
                duration: src.duration || def.duration,
                provider: src.provider || def.provider,
                status: status,
                badge: src.badge || (status === 'Completed' ? 'bg-success' : (status === 'In Progress' ? 'bg-primary' : 'bg-secondary')),
                url: src.url || def.url
            });
        } else {
            normalized.push(def);
        }
    }

    if (!normalized.some(c => c.status === 'In Progress' || c.status === 'Completed')) {
        normalized[0].status = 'In Progress';
        normalized[0].badge = 'bg-primary';
    }
    return normalized;
}

function _defaultPathway(topic) {
    const targetTopic = topic || localStorage.getItem('user_topic') || 'Python & Data Structures';
    const lang = localStorage.getItem('selected_language') || 'en';
    const enc = encodeURIComponent(targetTopic);
    if (lang === 'hi') {
        return [
            { step: 1, tier: 'चरण 1: आधारभूत दक्षता', title: `${targetTopic} के आधारभूत सिद्धांत`, duration: '8-12 घंटे', provider: 'iGOT कर्मयोगी / डिजिटल इंडिया', status: 'In Progress', badge: 'bg-primary', url: `https://igotkarmayogi.gov.in/search?q=Foundations+of+${enc}` },
            { step: 2, tier: 'चरण 2: व्यावहारिक दक्षता', title: `अनुप्रयुक्त ${targetTopic} और समस्या समाधान`, duration: '14-18 घंटे', provider: 'iGOT कर्मयोगी / MeitY', status: 'Locked', badge: 'bg-secondary', url: `https://igotkarmayogi.gov.in/search?q=Applied+${enc}` },
            { step: 3, tier: 'चरण 3: उन्नत विशेषज्ञता', title: `उन्नत ${targetTopic} और प्रशासनिक प्रणालियां`, duration: '20-25 घंटे', provider: 'iGOT कर्मयोगी / NIC', status: 'Locked', badge: 'bg-secondary', url: `https://igotkarmayogi.gov.in/search?q=Advanced+${enc}` },
        ];
    }
    return [
        { step: 1, tier: 'Step 1: Foundation', title: `Foundations of ${targetTopic}`, duration: '8-12 Hours', provider: 'iGOT Karmayogi / Digital India', status: 'In Progress', badge: 'bg-primary', url: `https://igotkarmayogi.gov.in/search?q=Foundations+of+${enc}` },
        { step: 2, tier: 'Step 2: Core Mastery', title: `Applied ${targetTopic} & Algorithmic Problem Solving`, duration: '14-18 Hours', provider: 'iGOT Karmayogi / MeitY', status: 'Locked', badge: 'bg-secondary', url: `https://igotkarmayogi.gov.in/search?q=Applied+${enc}` },
        { step: 3, tier: 'Step 3: Advanced Specialization', title: `Advanced ${targetTopic} & Production Systems`, duration: '20-25 Hours', provider: 'iGOT Karmayogi / NIC', status: 'Locked', badge: 'bg-secondary', url: `https://igotkarmayogi.gov.in/search?q=Advanced+${enc}` },
    ];
}

function _getFallbackQuestions(topic) {
    const lang = localStorage.getItem('selected_language') || 'en';
    const t = topic || "the subject";
    if (lang === 'hi') {
        const th = topic || "विषय";
        return [
            { id: 1, question: `${th} का मुख्य प्रशासनिक उद्देश्य और आधार क्या है?`, options: ["डेटा भंडारण", "प्रणाली प्रबंधन", "कोर संचालन ढांचा", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "कोर संचालन ढांचा", difficulty: "Easy", competency_tag: "बुनियादी बातें" },
            { id: 2, question: `${th} के संदर्भ में सबसे महत्वपूर्ण घटक क्या है?`, options: ["हार्डवेयर", "रणनीतिक योजना", "कार्यान्वयन मॉडल", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "कार्यान्वयन मॉडल", difficulty: "Easy", competency_tag: "मुख्य अवधारणाएं" },
            { id: 3, question: `आधुनिक परिवेश में ${th} को किस प्रकार लागू किया जाता है?`, options: ["मैन्युअल रूप से", "स्वचालित रूपरेखा द्वारा", "यह शायद ही कभी प्रयुक्त होता है", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "स्वचालित रूपरेखा द्वारा", difficulty: "Easy", competency_tag: "अनुप्रयोग" },
            { id: 4, question: `${th} को लागू करते समय मुख्य परिचालन चुनौती क्या है?`, options: ["कम लागत", "एकीकरण जटिलताएं", "अत्यधिक गति", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "एकीकरण जटिलताएं", difficulty: "Medium", competency_tag: "समस्या समाधान" },
            { id: 5, question: `${th} के लिए कौन सी कार्यप्रणाली सबसे उपयुक्त है?`, options: ["वाटरफॉल", "फुर्तीली और पुनरावृत्तीय (Agile)", "यादृच्छिक", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "फुर्तीली और पुनरावृत्तीय (Agile)", difficulty: "Medium", competency_tag: "पद्धति" },
            { id: 6, question: `${th} का मूल्यांकन करते समय कौन सा मीट्रिक सबसे उपयोगी है?`, options: ["रंग की गहराई", "दक्षता और सटीकता", "ध्वनि की मात्रा", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "दक्षता और सटीकता", difficulty: "Medium", competency_tag: "मूल्यांकन" },
            { id: 7, question: `${th} पर कौन सा मानक प्रत्यक्ष रूप से लागू होता है?`, options: ["ISO 9001", "उद्योग-विशिष्ट सर्वोत्तम प्रथाएं", "कोई नहीं", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "उद्योग-विशिष्ट सर्वोत्तम प्रथाएं", difficulty: "Medium", competency_tag: "मानक" },
            { id: 8, question: `${th} का विस्तार करते समय मुख्य बाधा क्या हो सकती है?`, options: ["नेटवर्क विलंबता", "संसाधनों की कमी और बाधाएं", "मॉनिटर का आकार", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "संसाधनों की कमी और बाधाएं", difficulty: "Hard", competency_tag: "आर्किटेक्चर" },
            { id: 9, question: `${th} लीगेसी प्रणालियों के साथ कैसे समन्वय करता है?`, options: ["यह उन्हें तुरंत बदल देता है", "एडेप्टर परतों और API की आवश्यकता होती है", "यह उन्हें अनदेखा करता है", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "एडेप्टर परतों और API की आवश्यकता होती है", difficulty: "Hard", competency_tag: "एकीकरण" },
            { id: 10, question: `${th} की सबसे उन्नत क्षमता क्या है?`, options: ["टाइपिंग", "पूर्वानुमानात्मक मॉडलिंग और स्वचालन", "प्रिंटिंग", "मुझे नहीं पता / मार्गदर्शन चाहिए"], correct_option: "पूर्वानुमानात्मक मॉडलिंग और स्वचालन", difficulty: "Hard", competency_tag: "उन्नत अवधारणाएं" }
        ];
    }
    return [
        { id: 1, question: `Which of the following best describes the core purpose of ${t}?`, options: ["Data storage", "System management", "Core operational framework", "I don't know / Need guidance"], correct_option: "Core operational framework", difficulty: "Easy", competency_tag: "Fundamentals" },
        { id: 2, question: `In the context of ${t}, what is the most critical component?`, options: ["Hardware", "Strategic planning", "Execution model", "I don't know / Need guidance"], correct_option: "Execution model", difficulty: "Easy", competency_tag: "Core Concepts" },
        { id: 3, question: `How is ${t} typically applied in modern environments?`, options: ["Manually", "Through automated frameworks", "It is rarely used", "I don't know / Need guidance"], correct_option: "Through automated frameworks", difficulty: "Easy", competency_tag: "Application" },
        { id: 4, question: `Which common challenge is associated with implementing ${t}?`, options: ["Low cost", "Integration complexities", "Too fast", "I don't know / Need guidance"], correct_option: "Integration complexities", difficulty: "Medium", competency_tag: "Problem Solving" },
        { id: 5, question: `What methodology best supports ${t}?`, options: ["Waterfall", "Agile and Iterative", "Randomized", "I don't know / Need guidance"], correct_option: "Agile and Iterative", difficulty: "Medium", competency_tag: "Methodology" },
        { id: 6, question: `When evaluating ${t}, which metric is most useful?`, options: ["Color depth", "Efficiency and accuracy", "Sound volume", "I don't know / Need guidance"], correct_option: "Efficiency and accuracy", difficulty: "Medium", competency_tag: "Evaluation" },
        { id: 7, question: `Which standard applies directly to ${t}?`, options: ["ISO 9001", "Industry-specific best practices", "None", "I don't know / Need guidance"], correct_option: "Industry-specific best practices", difficulty: "Medium", competency_tag: "Standards" },
        { id: 8, question: `What is a known edge case when scaling ${t}?`, options: ["Network latency", "Resource bottlenecks and constraints", "Monitor size", "I don't know / Need guidance"], correct_option: "Resource bottlenecks and constraints", difficulty: "Hard", competency_tag: "Architecture" },
        { id: 9, question: `How does ${t} interact with legacy systems?`, options: ["It replaces them instantly", "Requires adapter layers and APIs", "It ignores them", "I don't know / Need guidance"], correct_option: "Requires adapter layers and APIs", difficulty: "Hard", competency_tag: "Integration" },
        { id: 10, question: `What is the most advanced feature of ${t}?`, options: ["Typing", "Predictive modeling and automation", "Printing", "I don't know / Need guidance"], correct_option: "Predictive modeling and automation", difficulty: "Hard", competency_tag: "Advanced Concepts" }
    ];
}



// ─── Pragya AI Real-Time Assistant ──────────────────────────────────────────
window.sendPragyaQuery = async function () {
    const inputEl = document.getElementById('pragyaChatInput');
    const query = inputEl.value.trim();
    if (!query) return;

    const historyEl = document.getElementById('pragyaChatHistory');

    // Add User Message
    const userMsg = document.createElement('div');
    userMsg.className = 'mb-3 text-end animate-fade-in';
    userMsg.innerHTML = `<div class="d-inline-block bg-primary text-white p-2 rounded shadow-sm text-start" style="max-width: 85%; font-size: 0.9rem;">${_escapeHtml(query)}</div>`;
    historyEl.appendChild(userMsg);
    inputEl.value = '';

    // Scroll to bottom
    historyEl.scrollTop = historyEl.scrollHeight;

    // Add Loading Indicator
    const aiMsg = document.createElement('div');
    aiMsg.className = 'mb-3 animate-fade-in';
    aiMsg.innerHTML = `<div class="d-inline-block bg-white border p-2 rounded shadow-sm" style="max-width: 85%; font-size: 0.9rem;">
        <i class="fa-solid fa-spinner fa-spin text-warning me-2"></i> Thinking...
    </div>`;
    historyEl.appendChild(aiMsg);
    historyEl.scrollTop = historyEl.scrollHeight;

    const st = window._pragyaTopicState;
    const urlParams = new URLSearchParams(window.location.search);
    const courseTitle = (st && st.courseTitle) || document.getElementById('courseTitleDisplay')?.textContent || urlParams.get('course') || 'General Knowledge';
    const contextNotes = window._activeStudyNotes || '';
    const lang = (st && st.lang) || urlParams.get('lang') || localStorage.getItem('selected_language') || 'en';

    const chatController = new AbortController();
    const chatTid = setTimeout(() => chatController.abort(), 14000);
    try {
        const resp = await fetch(`${BACKEND}/pragya_chat`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                course_title: courseTitle,
                context_notes: contextNotes,
                query: query,
                language: lang
            }),
            signal: chatController.signal
        });

        if (!resp.ok) throw new Error('API Error');
        const data = await resp.json();

        const answerText = data.response || data.reply || '';
        const formattedReply = window.renderFormattedMarkdown(answerText);

        aiMsg.innerHTML = `<div class="d-inline-block bg-white border p-2 rounded shadow-sm study-markdown-body" style="max-width: 95%; font-size: 0.9rem;">${formattedReply}</div>`;
    } catch (e) {
        aiMsg.innerHTML = `<div class="d-inline-block bg-white border border-danger text-danger p-2 rounded shadow-sm" style="max-width: 85%; font-size: 0.9rem;">
            <i class="fa-solid fa-circle-exclamation me-1"></i> ${e && e.name === 'AbortError' ? 'Pragya AI timed out. Please try again.' : 'Failed to connect to Pragya AI.'}
        </div>`;
    } finally {
        clearTimeout(chatTid);
    }
    historyEl.scrollTop = historyEl.scrollHeight;
};

// ─── Skill Gaps ────────────────────────────────────────────────────────────────
window.renderSkillGaps = function () {
    const container = document.getElementById('skillBarsContainer');
    if (!container) return;

    let compMap = {};
    try {
        compMap = JSON.parse(sessionStorage.getItem('kp_competency') || localStorage.getItem('kp_competency') || localStorage.getItem('diagnostic_competencies') || '{}');
    } catch (e) {
        compMap = {};
    }

    const entries = Object.entries(compMap).map(([tag, val]) => {
        const total = val && val.total ? Number(val.total) : 0;
        const correct = val && val.correct ? Number(val.correct) : 0;
        const percent = total > 0 ? Math.round((correct / total) * 100) : Math.round(Number(val?.score || 0));
        return { tag, percent };
    });

    if (entries.length === 0) {
        let gaps = [];
        try {
            gaps = JSON.parse(localStorage.getItem('diagnostic_weaknesses') || '[]');
        } catch (_) {
            gaps = [];
        }
        if (!Array.isArray(gaps) || gaps.length === 0) {
            container.innerHTML = '<div class="alert alert-success">No critical gaps detected. You are highly proficient!</div>';
            return;
        }
        gaps.forEach(g => entries.push({ tag: g, percent: 0 }));
    }

    container.innerHTML = entries.map(({ tag, percent }) => {
        const barColor = percent < 40 ? 'bg-danger' : (percent < 80 ? 'bg-warning' : 'bg-success');
        return `
            <div class="mb-3">
                <div class="d-flex justify-content-between">
                    <span class="fw-semibold text-dark">${_escapeHtml(tag)}</span>
                    <span class="text-muted small">${percent}% Mastery</span>
                </div>
                <div class="progress mt-1" style="height: 10px;">
                    <div class="progress-bar ${barColor}" role="progressbar" style="width: ${percent}%" aria-valuenow="${percent}" aria-valuemin="0" aria-valuemax="100"></div>
                </div>
            </div>
        `;
    }).join('');
};

// ─── Auto-init ────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    try {
        const lang = localStorage.getItem('selected_language') || 'en';
        if (typeof window.applyLanguage === 'function') window.applyLanguage(lang);

        if (window.location.pathname.includes('assessment.html')) {
            window.renderDiagnosticQuiz();
        }
        if (window.location.pathname.includes('dashboard.html')) {
            window.renderCoursePathway();
        }

        if (document.getElementById('skillBarsContainer')) {
            window.renderSkillGaps();
        }
    } catch (err) {
        console.error('[ui_logic bootstrap error]', err);
    }
});