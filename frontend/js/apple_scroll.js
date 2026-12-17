// /frontend/js/apple_scroll.js
// Fluid Apple-Style Micro-Interactions, SVG Readiness Gauge, Reading Progress & Scroll Reveal

(function () {
    'use strict';

    const prefersReducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // ─── 1. Viewport Staggered Reveal Observer ──────────────────────────────────
    const observerOptions = {
        root: null,
        rootMargin: '0px 0px -40px 0px',
        threshold: 0.08
    };

    let revealObserver = null;

    if ('IntersectionObserver' in window && !prefersReducedMotion) {
        revealObserver = new IntersectionObserver((entries, observer) => {
            entries.forEach((entry, idx) => {
                if (entry.isIntersecting) {
                    const el = entry.target;
                    const delay = Math.min((idx * 40), 200);
                    setTimeout(() => {
                        el.classList.add('in-viewport');
                    }, delay);
                    observer.unobserve(el);
                }
            });
        }, observerOptions);
    }

    window.observeNewElements = function (rootEl = document) {
        const targets = rootEl.querySelectorAll('.card-karmayogi, .card, .custom-radio-wrapper, .mcq-option, .stat-card');
        if (prefersReducedMotion || !revealObserver) {
            targets.forEach(target => target.classList.add('in-viewport'));
            return;
        }
        targets.forEach(target => {
            if (!target.classList.contains('in-viewport')) {
                target.style.transition = 'opacity 0.45s cubic-bezier(0.16, 1, 0.3, 1), transform 0.45s cubic-bezier(0.16, 1, 0.3, 1)';
                revealObserver.observe(target);
            }
        });
    };

    // ─── 2. Voice Tutor Soundwave Visualizer Helper ─────────────────────────────
    window.startSoundWaveAnimation = function () {
        const visualizers = document.querySelectorAll('.soundwave-visualizer');
        visualizers.forEach(v => v.classList.add('playing'));
    };

    window.stopSoundWaveAnimation = function () {
        const visualizers = document.querySelectorAll('.soundwave-visualizer');
        visualizers.forEach(v => v.classList.remove('playing'));
    };

    // ─── 3. SVG Circular Readiness Gauge Controller ─────────────────────────────
    window.updateReadinessGauge = function (rawScore) {
        const gauges = document.querySelectorAll('.kp-readiness-gauge');
        if (!gauges.length) return;

        let score = parseFloat(rawScore);
        if (Number.isNaN(score)) {
            const heroEl = document.getElementById('heroScoreDisplay');
            const fromDom = heroEl ? parseFloat(heroEl.textContent) : NaN;
            const fromStorage = parseFloat(localStorage.getItem('diagnostic_score') || '0');
            score = !Number.isNaN(fromDom) ? fromDom : (!Number.isNaN(fromStorage) ? fromStorage : 0);
        }
        score = Math.max(0, Math.min(100, Math.round(score)));

        const radius = 42;
        const circumference = 2 * Math.PI * radius;
        const offset = circumference * (1 - score / 100);
        const strokeColor = score >= 80 ? '#059669' : (score >= 40 ? '#D97706' : '#DC2626');

        gauges.forEach(gauge => {
            const arc = gauge.querySelector('.kp-gauge-arc');
            const text = gauge.querySelector('.kp-gauge-value');
            if (arc) {
                arc.style.strokeDasharray = circumference.toFixed(2);
                arc.style.stroke = strokeColor;
                arc.style.setProperty('--kp-gauge-circumference', circumference.toFixed(2));
                arc.style.setProperty('--kp-gauge-offset', offset.toFixed(2));
                if (prefersReducedMotion) {
                    arc.style.strokeDashoffset = offset.toFixed(2);
                } else {
                    // Trigger smooth GPU/paint draw from full circumference to target offset
                    arc.style.strokeDashoffset = circumference.toFixed(2);
                    requestAnimationFrame(() => {
                        requestAnimationFrame(() => {
                            arc.style.transition = 'stroke-dashoffset 1.05s cubic-bezier(0.16, 1, 0.3, 1), stroke 0.3s ease';
                            arc.style.strokeDashoffset = offset.toFixed(2);
                        });
                    });
                }
            }
            if (text) {
                text.textContent = score + '%';
            }
        });
    };

    function maybeInjectAssessmentGauge(quizContainer) {
        if (!quizContainer) return;
        const isCompletionCard = quizContainer.querySelector('#retakeAssessmentBtn') ||
            (quizContainer.textContent && quizContainer.textContent.includes('Assessment Completed'));
        if (!isCompletionCard || quizContainer.querySelector('.kp-readiness-gauge')) return;

        const targetCard = quizContainer.querySelector('.card');
        if (!targetCard) return;

        const score = parseFloat(localStorage.getItem('diagnostic_score') || '0') || 0;
        const gaugeWrap = document.createElement('div');
        gaugeWrap.className = 'tw:my-4 tw:flex tw:flex-col tw:items-center tw:justify-center tw:gap-2 tw:animate-fade-up tw:motion-reduce:animate-none';
        gaugeWrap.innerHTML = `
            <div class="kp-readiness-gauge tw:relative tw:inline-flex tw:items-center tw:justify-center" style="width:112px;height:112px;">
                <svg viewBox="0 0 100 100" class="tw:w-full tw:h-full" style="transform:rotate(-90deg);" aria-hidden="true">
                    <circle cx="50" cy="50" r="42" fill="none" stroke="#E2E8F0" stroke-width="8"></circle>
                    <circle class="kp-gauge-arc" cx="50" cy="50" r="42" fill="none" stroke="#059669" stroke-width="8" stroke-linecap="round" stroke-dasharray="263.89" stroke-dashoffset="263.89"></circle>
                </svg>
                <div class="tw:absolute tw:inset-0 tw:flex tw:flex-col tw:items-center tw:justify-center">
                    <span class="kp-gauge-value tw:text-xl tw:font-extrabold tw:text-navy">0%</span>
                    <span class="tw:text-[10px] tw:font-semibold tw:uppercase tw:tracking-wider tw:text-slate-500">Readiness</span>
                </div>
            </div>
        `;

        const actionRow = targetCard.querySelector('.mt-4');
        if (actionRow) {
            targetCard.insertBefore(gaugeWrap, actionRow);
        } else {
            targetCard.appendChild(gaugeWrap);
        }
        window.updateReadinessGauge(score);
    }

    // ─── 4. Thin Top Reading Progress Bar (Study & Knowledge Hub) ──────────────
    function initReadingProgressBar() {
        const bar = document.getElementById('readingProgressBar');
        if (!bar) return;

        let ticking = false;
        const updateProgress = () => {
            ticking = false;
            const docEl = document.documentElement;
            const scrollTop = window.scrollY || docEl.scrollTop || 0;
            const scrollHeight = docEl.scrollHeight - docEl.clientHeight;
            const ratio = scrollHeight > 0 ? Math.min(1, Math.max(0, scrollTop / scrollHeight)) : 0;
            bar.style.transform = `scaleX(${ratio.toFixed(4)})`;
        };

        window.addEventListener('scroll', () => {
            if (!ticking) {
                ticking = true;
                requestAnimationFrame(updateProgress);
            }
        }, { passive: true });
        updateProgress();
    }

    // ─── 5. Dynamic DOM Mutation Observer for Injected Content ───────────────────
    document.addEventListener('DOMContentLoaded', () => {
        try {
            window.observeNewElements();
            window.updateReadinessGauge();
            initReadingProgressBar();

            const heroScoreEl = document.getElementById('heroScoreDisplay');
            if (heroScoreEl && window.MutationObserver) {
                const scoreObserver = new MutationObserver(() => {
                    window.updateReadinessGauge(parseFloat(heroScoreEl.textContent));
                });
                scoreObserver.observe(heroScoreEl, { childList: true, characterData: true, subtree: true });
            }

            const quizContainer = document.getElementById('quizContainer');
            if (quizContainer) {
                maybeInjectAssessmentGauge(quizContainer);
            }

            // Observe dynamic container updates (Quiz questions, MCQs, Pathway cards)
            const liveContainers = [
                quizContainer,
                document.getElementById('pathwayCards'),
                document.getElementById('studyNotesContainer'),
                document.getElementById('mcqContainer'),
                document.getElementById('skillBarsContainer')
            ].filter(Boolean);

            if (window.MutationObserver) {
                const mutObserver = new MutationObserver((mutations) => {
                    mutations.forEach(mutation => {
                        if (mutation.addedNodes.length > 0) {
                            window.observeNewElements(mutation.target);
                            if (quizContainer && (mutation.target === quizContainer || quizContainer.contains(mutation.target))) {
                                maybeInjectAssessmentGauge(quizContainer);
                            }
                        }
                    });
                });

                liveContainers.forEach(container => {
                    mutObserver.observe(container, { childList: true, subtree: true });
                });
            }
        } catch (err) {
            console.error('[apple_scroll.js DOMContentLoaded error]', err);
        }
    });

})();
