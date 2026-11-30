(function () {
    var installButton = document.getElementById('install-app');
    var installLabel = document.getElementById('install-button-label');
    var installDialog = document.getElementById('install-dialog');
    var installInstructions = document.getElementById('install-instructions');
    var closeDialogButton = document.getElementById('close-install-dialog');
    var deferredPrompt = null;

    if (!installButton) return;

    var userAgent = navigator.userAgent || '';
    var isIOS = /iPad|iPhone|iPod/i.test(userAgent) ||
        (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var platform = /Android/i.test(userAgent) ? 'android' :
        isIOS ? 'ios' : /Macintosh|Mac OS X/i.test(userAgent) ? 'mac' : 'desktop';

    var installInstructionsByPlatform = {
        android: 'Open this page in Chrome, tap the three-dot menu, then choose Install app or Add to Home screen.',
        ios: 'Open this page in Safari, tap the Share button, choose Add to Home Screen, then tap Add.',
        mac: 'In Chrome or Edge, use the install icon in the address bar or the browser menu. In Safari 17 or later, choose File > Add to Dock.',
        desktop: 'In Chrome or Edge, use the install icon in the address bar or choose Install CURYENT from the browser menu.'
    };

    installLabel.textContent = platform === 'ios' ? 'Add CURYENT to Home Screen' :
        platform === 'android' ? 'Install on Android' :
        platform === 'mac' ? 'Install on Mac' : 'Install on computer';

    function showInstructions() {
        installInstructions.textContent = installInstructionsByPlatform[platform];
        if (typeof installDialog.showModal === 'function') {
            installDialog.showModal();
        }
    }

    function markInstalled() {
        installLabel.textContent = 'CURYENT is installed';
        installButton.disabled = true;
    }

    if (window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true) {
        markInstalled();
    }

    window.addEventListener('beforeinstallprompt', function (event) {
        event.preventDefault();
        deferredPrompt = event;
    });

    window.addEventListener('appinstalled', markInstalled);

    installButton.addEventListener('click', async function () {
        if (!deferredPrompt) {
            showInstructions();
            return;
        }

        var promptEvent = deferredPrompt;
        deferredPrompt = null;
        await promptEvent.prompt();
        var choice = await promptEvent.userChoice;
        if (choice.outcome === 'accepted') markInstalled();
    });

    closeDialogButton.addEventListener('click', function () {
        installDialog.close();
    });

    installDialog.addEventListener('click', function (event) {
        if (event.target === installDialog) installDialog.close();
    });

    function registerServiceWorker() {
        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/service-worker.js').catch(function (error) {
                console.error('CURYENT service worker registration failed:', error);
            });
        }
    }

    if (document.readyState === 'complete') {
        registerServiceWorker();
    } else {
        window.addEventListener('load', registerServiceWorker, { once: true });
    }
})();