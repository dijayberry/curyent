(function () {
    var tour = document.getElementById('product-tour');
    var card = document.getElementById('product-tour-card');
    var spotlight = document.getElementById('product-tour-spotlight');
    var title = document.getElementById('product-tour-title');
    var copy = document.getElementById('product-tour-copy');
    var example = document.getElementById('product-tour-example');
    var counter = document.getElementById('product-tour-counter');
    var progress = document.getElementById('product-tour-progress');
    var backButton = document.getElementById('product-tour-back');
    var nextButton = document.getElementById('product-tour-next');
    var closeButton = document.getElementById('product-tour-close');
    var replayButton = document.getElementById('start-product-tour');
    var storageKey = 'curyent_home_tour_seen_v1';
    var currentStep = 0;
    var renderToken = 0;
    var tourOpen = false;
    var previousFocus = null;

    if (!tour || !card || !replayButton) return;

    var steps = [
        {
            title: 'Welcome to CURYENT',
            copy: 'Find event professionals, explore their listings, and send booking requests. This quick tour shows you where to begin.',
            example: 'Example search: DJ'
        },
        {
            title: 'Search for a service',
            copy: 'Search by provider name, service type, or location. Choose a result to open that provider’s booking page.',
            example: 'Try a search such as “photographer” or “Nairobi”.',
            selector: '#search-input'
        },
        {
            title: 'Browse service categories',
            copy: 'Explore the homepage sections for DJs, venues, photographers, tents, and caterers. Scroll through the sections to find the service you need.',
            selector: '#djs .role-section-header'
        },
        {
            title: 'See provider listings',
            copy: 'Use View All to see more providers in a category, or select a provider card to continue to its booking page and send a request.',
            selector: '#djs .view-all-btn'
        },
        {
            title: 'Manage your CURYENT activity',
            copy: 'Use Account or Sign In to get started. After signing in, you can follow bookings and chat with providers from the navigation menu.'
        }
    ];

    function hasSeenTour() {
        try {
            return window.localStorage.getItem(storageKey) === 'true';
        } catch (error) {
            return true;
        }
    }

    function rememberTour() {
        try {
            window.localStorage.setItem(storageKey, 'true');
        } catch (error) {
            // The tour remains available from the footer if storage is disabled.
        }
    }

    function getStepTarget(step) {
        if (step.selector) return document.querySelector(step.selector);
        if (step === steps[steps.length - 1]) {
            var isMobile = window.matchMedia('(max-width: 600px)').matches;
            return document.querySelector(isMobile ? '.nav-btn' : '.nav-links');
        }
        return null;
    }

    function positionCard(target) {
        if (!target || !target.getClientRects().length) {
            tour.classList.add('is-intro');
            spotlight.hidden = true;
            card.style.top = '';
            card.style.left = '';
            card.style.transform = '';
            return;
        }

        tour.classList.remove('is-intro');
        spotlight.hidden = false;
        var targetRect = target.getBoundingClientRect();
        var inset = 6;
        var left = Math.max(4, targetRect.left - inset);
        var top = Math.max(4, targetRect.top - inset);
        spotlight.style.left = left + 'px';
        spotlight.style.top = top + 'px';
        spotlight.style.width = Math.min(window.innerWidth - left - 4, targetRect.width + inset * 2) + 'px';
        spotlight.style.height = Math.min(window.innerHeight - top - 4, targetRect.height + inset * 2) + 'px';

        card.style.transform = 'none';
        var cardRect = card.getBoundingClientRect();
        var cardLeft = Math.max(16, Math.min(
            targetRect.left + targetRect.width / 2 - cardRect.width / 2,
            window.innerWidth - cardRect.width - 16
        ));
        var roomBelow = window.innerHeight - targetRect.bottom;
        var cardTop = roomBelow >= cardRect.height + 24 ? targetRect.bottom + 16 : targetRect.top - cardRect.height - 16;
        cardTop = Math.max(16, Math.min(cardTop, window.innerHeight - cardRect.height - 16));
        card.style.left = cardLeft + 'px';
        card.style.top = cardTop + 'px';
    }

    function renderStep(index) {
        currentStep = Math.max(0, Math.min(index, steps.length - 1));
        var step = steps[currentStep];
        var token = ++renderToken;
        title.textContent = step.title;
        copy.textContent = step.copy;
        example.textContent = step.example || '';
        example.hidden = !step.example;
        counter.textContent = 'Step ' + (currentStep + 1) + ' of ' + steps.length;
        progress.style.width = ((currentStep + 1) / steps.length * 100) + '%';
        backButton.disabled = currentStep === 0;
        nextButton.textContent = currentStep === 0 ? 'Start tour' :
            currentStep === steps.length - 1 ? 'Finish' : 'Next';

        var target = getStepTarget(step);
        if (target && target.getClientRects().length) {
            var behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
            target.scrollIntoView({ behavior: behavior, block: 'center', inline: 'nearest' });
            window.setTimeout(function () {
                if (token === renderToken && tourOpen) positionCard(target);
            }, behavior === 'smooth' ? 350 : 0);
        } else {
            positionCard(null);
        }
    }

    function openTour() {
        if (tourOpen) return;
        previousFocus = document.activeElement;
        tourOpen = true;
        tour.hidden = false;
        tour.setAttribute('aria-hidden', 'false');
        renderStep(0);
        window.setTimeout(function () {
            if (tourOpen) nextButton.focus();
        }, 0);
    }

    function closeTour() {
        if (!tourOpen) return;
        tourOpen = false;
        renderToken += 1;
        rememberTour();
        tour.hidden = true;
        tour.setAttribute('aria-hidden', 'true');
        if (previousFocus && document.contains(previousFocus) && typeof previousFocus.focus === 'function') {
            previousFocus.focus();
        }
    }

    replayButton.addEventListener('click', openTour);
    closeButton.addEventListener('click', closeTour);
    backButton.addEventListener('click', function () {
        if (currentStep > 0) renderStep(currentStep - 1);
    });
    nextButton.addEventListener('click', function () {
        if (currentStep === steps.length - 1) {
            closeTour();
        } else {
            renderStep(currentStep + 1);
        }
    });

    tour.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') {
            event.preventDefault();
            closeTour();
            return;
        }

        if (event.key !== 'Tab') return;
        var focusable = Array.prototype.slice.call(tour.querySelectorAll('button:not(:disabled)'));
        if (!focusable.length) return;
        var first = focusable[0];
        var last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    });

    window.addEventListener('resize', function () {
        if (!tourOpen) return;
        positionCard(getStepTarget(steps[currentStep]));
    });

    window.setTimeout(function () {
        if (!hasSeenTour()) openTour();
    }, 700);
})();