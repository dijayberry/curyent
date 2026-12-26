(function () {
    var installButton = document.getElementById('install-app');
    var installLabel = document.getElementById('install-button-label');
    var installDialog = document.getElementById('install-dialog');
    var installInstructions = document.getElementById('install-instructions');
    var closeInstallDialogButton = document.getElementById('close-install-dialog');
    var uninstallButton = document.getElementById('uninstall-app');
    var uninstallDialog = document.getElementById('uninstall-dialog');
    var uninstallInstructions = document.getElementById('uninstall-instructions');
    var closeUninstallDialogButton = document.getElementById('close-uninstall-dialog');
    var deferredPrompt = null;
    var installedSessionKey = 'curyent-installed-this-session';
    var userAgent = navigator.userAgent || '';
    var isIOS = /iPad|iPhone|iPod/i.test(userAgent) ||
        (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var platform = /Android/i.test(userAgent) ? 'android' :
        isIOS ? 'ios' : /Macintosh|Mac OS X/i.test(userAgent) ? 'mac' : 'desktop';
    var isStandalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
        navigator.standalone === true;

    var installInstructionsByPlatform = {
        android: 'Open this page in Chrome, tap the three-dot menu, then choose Install app or Add to Home screen.',
        ios: 'Open this page in Safari, tap the Share button, choose Add to Home Screen, then tap Add.',
        mac: 'In Chrome or Edge, use the install icon in the address bar or the browser menu. In Safari 17 or later, choose File > Add to Dock.',
        desktop: 'In Chrome or Edge, use the install icon in the address bar or choose Install CURYENT from the browser menu.'
    };
    var uninstallInstructionsByPlatform = {
        android: 'Find the CURYENT icon on your device, touch and hold it, then choose Remove app or Uninstall. You may also open App info and tap Uninstall.',
        ios: 'Touch and hold the CURYENT icon on your Home Screen, tap Remove App, then choose Delete Bookmark or Delete App if offered.',
        mac: 'In Chrome or Edge, open the browser Apps or Manage apps page, choose CURYENT, then select Uninstall. If you added CURYENT to the Dock with Safari, right-click its Dock icon and choose Options > Remove from Dock.',
        desktop: 'In Chrome or Edge, open the browser Apps or Manage apps page, choose CURYENT, then select Uninstall. You can also remove it from your device’s installed-app settings if it appears there.'
    };

    function wasInstalledThisSession() {
        try {
            return window.sessionStorage.getItem(installedSessionKey) === 'true';
        } catch (error) {
            return false;
        }
    }

    function rememberInstalledThisSession() {
        try {
            window.sessionStorage.setItem(installedSessionKey, 'true');
        } catch (error) {
            // The installed display mode still identifies the app if storage is unavailable.
        }
    }

    function setInstalledState() {
        rememberInstalledThisSession();
        if (installButton) installButton.hidden = true;
        if (uninstallButton) uninstallButton.hidden = false;
    }

    function showDialog(dialog, instructions, message) {
        if (!dialog || !instructions) return;
        instructions.textContent = message;
        if (typeof dialog.showModal === 'function') {
            dialog.showModal();
        } else {
            window.alert(message);
        }
    }

    if (installButton) {
        installLabel.textContent = platform === 'ios' ? 'Add CURYENT to Home Screen' :
            platform === 'android' ? 'Install on Android' :
            platform === 'mac' ? 'Install on Mac' : 'Install on computer';
        installButton.hidden = isStandalone || wasInstalledThisSession();

        installButton.addEventListener('click', async function () {
            if (!deferredPrompt) {
                showDialog(installDialog, installInstructions, installInstructionsByPlatform[platform]);
                return;
            }

            var promptEvent = deferredPrompt;
            deferredPrompt = null;
            await promptEvent.prompt();
            await promptEvent.userChoice;
        });

        window.addEventListener('beforeinstallprompt', function (event) {
            event.preventDefault();
            deferredPrompt = event;
        });
    }

    if (uninstallButton) {
        uninstallButton.hidden = !(isStandalone || wasInstalledThisSession());
        uninstallButton.addEventListener('click', function () {
            showDialog(uninstallDialog, uninstallInstructions, uninstallInstructionsByPlatform[platform]);
        });
    }

    window.addEventListener('appinstalled', setInstalledState);

    if (closeInstallDialogButton && installDialog) {
        closeInstallDialogButton.addEventListener('click', function () {
            installDialog.close();
        });
        installDialog.addEventListener('click', function (event) {
            if (event.target === installDialog) installDialog.close();
        });
    }

    if (closeUninstallDialogButton && uninstallDialog) {
        closeUninstallDialogButton.addEventListener('click', function () {
            uninstallDialog.close();
        });
        uninstallDialog.addEventListener('click', function (event) {
            if (event.target === uninstallDialog) uninstallDialog.close();
        });
    }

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