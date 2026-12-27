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
    var pushButton = document.getElementById('push-notifications-toggle');
    var pushButtonLabel = document.getElementById('push-notifications-label');
    var pushStatus = document.getElementById('push-notifications-status');
    var deferredPrompt = null;
    var installedSessionKey = 'curyent-installed-this-session';
    var userAgent = navigator.userAgent || '';
    var isIOS = /iPad|iPhone|iPod/i.test(userAgent) ||
        (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var platform = /Android/i.test(userAgent) ? 'android' :
        isIOS ? 'ios' : /Macintosh|Mac OS X/i.test(userAgent) ? 'mac' : 'desktop';
    var isStandalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
        navigator.standalone === true;

    function updateAppBadge(unreadCount) {
        if (!isStandalone) return;
        if (typeof navigator.setAppBadge !== 'function' && typeof navigator.clearAppBadge !== 'function') return;

        var count = Number(unreadCount);
        if (!isFinite(count) || count < 0) return;
        count = Math.floor(count);

        var badgeUpdate;
        if (count > 0) {
            if (typeof navigator.setAppBadge !== 'function') return;
            badgeUpdate = navigator.setAppBadge(count);
        } else if (typeof navigator.clearAppBadge === 'function') {
            badgeUpdate = navigator.clearAppBadge();
        } else if (typeof navigator.setAppBadge === 'function') {
            badgeUpdate = navigator.setAppBadge(0);
        } else {
            return;
        }
        Promise.resolve(badgeUpdate).catch(function () {});
    }

    window.curyentUpdateAppBadge = updateAppBadge;

    function syncAppBadge() {
        if (!isStandalone || document.visibilityState === 'hidden') return;
        fetch('/api/notifications/unread-count', {
            credentials: 'same-origin',
            cache: 'no-store'
        }).then(function (response) {
            if (response.status === 401) {
                updateAppBadge(0);
                return null;
            }
            return response.ok ? response.json() : null;
        }).then(function (result) {
            if (result && result.success) updateAppBadge(result.unread_count);
        }).catch(function () {});
    }

    syncAppBadge();
    window.addEventListener('focus', syncAppBadge);
    document.addEventListener('visibilitychange', syncAppBadge);
    window.setInterval(syncAppBadge, 30000);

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

    function setPushStatus(message) {
        if (pushStatus) pushStatus.textContent = message;
    }

    function base64UrlToUint8Array(value) {
        var padding = '='.repeat((4 - value.length % 4) % 4);
        var base64 = (value + padding).replace(/-/g, '+').replace(/_/g, '/');
        var rawData = window.atob(base64);
        var output = new Uint8Array(rawData.length);
        for (var index = 0; index < rawData.length; index += 1) {
            output[index] = rawData.charCodeAt(index);
        }
        return output;
    }

    async function configurePushNotifications(registration) {
        if (!pushButton || !isStandalone) return;
        pushButton.hidden = false;

        if (!('PushManager' in window) || !('Notification' in window)) {
            pushButton.disabled = true;
            setPushStatus('This app or browser does not support background notifications.');
            return;
        }

        try {
            var configResponse = await fetch('/api/notifications/push-config', { credentials: 'same-origin' });
            var config = await configResponse.json();
            if (!configResponse.ok || !config.enabled || !config.public_key) {
                pushButton.disabled = true;
                setPushStatus('Background notifications are not configured for CURYENT yet.');
                return;
            }

            var subscription = await registration.pushManager.getSubscription();
            if (subscription && Notification.permission === 'granted') {
                pushButtonLabel.textContent = 'Turn off background alerts';
                setPushStatus('Background alerts are on for this device.');
            } else {
                pushButtonLabel.textContent = 'Enable background alerts';
                setPushStatus(Notification.permission === 'denied' ?
                    'Allow notifications in your device or browser settings to turn alerts on.' :
                    'Turn this on to get CURYENT alerts while the installed app is closed.');
            }

            pushButton.disabled = Notification.permission === 'denied' && !subscription;
            pushButton.addEventListener('click', async function () {
                pushButton.disabled = true;
                try {
                    var activeSubscription = subscription;
                    if (activeSubscription) {
                        var removeResponse = await fetch('/api/notifications/push-subscription', {
                            method: 'DELETE',
                            credentials: 'same-origin',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ endpoint: activeSubscription.endpoint })
                        });
                        if (!removeResponse.ok) throw new Error('Could not remove push subscription');
                        await activeSubscription.unsubscribe();
                        subscription = null;
                        pushButtonLabel.textContent = 'Enable background alerts';
                        setPushStatus('Background alerts are off for this device.');
                        return;
                    }

                    var permission = Notification.permission;
                    if (permission !== 'granted') permission = await Notification.requestPermission();
                    if (permission !== 'granted') {
                        setPushStatus('Notifications were not allowed. You can enable them in device or browser settings.');
                        return;
                    }

                    activeSubscription = await registration.pushManager.getSubscription();
                    if (!activeSubscription) {
                        activeSubscription = await registration.pushManager.subscribe({
                            userVisibleOnly: true,
                            applicationServerKey: base64UrlToUint8Array(config.public_key)
                        });
                    }
                    var saveResponse = await fetch('/api/notifications/push-subscription', {
                        method: 'POST',
                        credentials: 'same-origin',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ subscription: activeSubscription.toJSON() })
                    });
                    if (!saveResponse.ok) {
                        await activeSubscription.unsubscribe();
                        throw new Error('Could not save push subscription');
                    }
                    subscription = activeSubscription;
                    pushButtonLabel.textContent = 'Turn off background alerts';
                    setPushStatus('Background alerts are on for this device.');
                } catch (error) {
                    setPushStatus('Could not update background alerts. Please try again.');
                } finally {
                    pushButton.disabled = Notification.permission === 'denied' &&
                        !subscription;
                }
            });

            var signoutForm = document.getElementById('signout-form');
            if (signoutForm) {
                signoutForm.addEventListener('submit', function (event) {
                    event.preventDefault();
                    (async function () {
                        try {
                            var signoutSubscription = await registration.pushManager.getSubscription();
                            if (signoutSubscription) {
                                await fetch('/api/notifications/push-subscription', {
                                    method: 'DELETE',
                                    credentials: 'same-origin',
                                    headers: { 'Content-Type': 'application/json' },
                                    body: JSON.stringify({ endpoint: signoutSubscription.endpoint })
                                });
                                await signoutSubscription.unsubscribe();
                            }
                        } catch (error) {
                            // Continue signing out even if push cleanup is unavailable.
                        }
                        signoutForm.submit();
                    })();
                });
            }
        } catch (error) {
            pushButton.disabled = true;
            setPushStatus('Could not check background notification settings.');
        }
    }

    function registerServiceWorker() {
        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/service-worker.js')
                .then(configurePushNotifications)
                .catch(function (error) {
                    console.error('CURYENT service worker registration failed:', error);
                    if (pushButton && isStandalone) {
                        pushButton.hidden = false;
                        pushButton.disabled = true;
                        setPushStatus('Could not prepare background notifications on this device.');
                    }
                });
        } else if (pushButton && isStandalone) {
            pushButton.hidden = false;
            pushButton.disabled = true;
            setPushStatus('This browser does not support background notifications.');
        }
    }

    if (document.readyState === 'complete') {
        registerServiceWorker();
    } else {
        window.addEventListener('load', registerServiceWorker, { once: true });
    }
})();