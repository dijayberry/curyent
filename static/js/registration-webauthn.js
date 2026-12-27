(function () {
    var form = document.querySelector('.profile-form');
    if (!form) return;

    var submitButton = form.querySelector('button[type="submit"], input[type="submit"]');
    var status = document.createElement('p');
    status.className = 'field-status';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    if (submitButton) submitButton.parentNode.insertBefore(status, submitButton);

    function setStatus(message, isError) {
        status.className = 'field-status ' + (isError ? 'error' : 'checking');
        status.textContent = message;
    }

    function delay(milliseconds) {
        return new Promise(function (resolve) { window.setTimeout(resolve, milliseconds); });
    }

    async function ensureDeviceAccountCapacity(form) {
        var statusResponse = await fetch('/api/device-account-status', {
            credentials: 'same-origin',
            cache: 'no-store'
        });
        var deviceStatus = await statusResponse.json();
        if (!statusResponse.ok || !deviceStatus.success) {
            throw new Error(deviceStatus.message || 'Could not check this browser profile’s account allowance.');
        }
        if (deviceStatus.can_create_account) return;

        var accepted = window.confirm(
            'This browser profile has used its three free accounts. Pay KSh 133 by M-Pesa for 30 days of additional account registrations? The pass starts only after payment is confirmed, does not renew automatically, and existing accounts remain usable after it expires.'
        );
        if (!accepted) throw new Error('No payment was requested and no account was created.');

        var phoneField = form.elements.namedItem('phone');
        var phone = phoneField ? phoneField.value.trim() : '';
        if (!phone) throw new Error('Enter your phone number before requesting the M-Pesa prompt.');

        setStatus('Requesting the KSh 133 M-Pesa prompt…', false);
        var startResponse = await fetch('/api/device-subscription/start', {
            method: 'POST',
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ phone: phone })
        });
        var payment = await startResponse.json();
        if (!startResponse.ok || !payment.success) {
            throw new Error(payment.message || 'Could not start the M-Pesa payment.');
        }
        if (payment.already_allowed) return;

        setStatus(payment.message || 'Check your phone and complete the M-Pesa prompt. Waiting for confirmation…', false);
        for (var attempt = 0; attempt < 60; attempt++) {
            await delay(2000);
            var paymentResponse = await fetch(
                '/api/device-subscription/status/' + encodeURIComponent(payment.payment_id),
                { credentials: 'same-origin', cache: 'no-store' }
            );
            var paymentStatus = await paymentResponse.json();
            if (!paymentResponse.ok || !paymentStatus.success) {
                throw new Error(paymentStatus.message || 'Could not check the M-Pesa payment status.');
            }
            if (paymentStatus.status === 'paid') {
                setStatus('Payment confirmed. Continuing with secure account creation…', false);
                return;
            }
            if (paymentStatus.status === 'failed' || paymentStatus.status === 'amount_mismatch') {
                throw new Error('The payment was not confirmed. No additional-account pass was activated.');
            }
            if (attempt % 10 === 9) {
                setStatus('Still waiting for M-Pesa confirmation. Do not approve another prompt; checking again…', false);
            }
        }
        throw new Error('Payment is still pending. If you approved it, wait and submit again; CURYENT will check the same request and will not send another prompt.');
    }

    function decodeBase64Url(value) {
        var base64 = value.replace(/-/g, '+').replace(/_/g, '/');
        base64 += '='.repeat((4 - base64.length % 4) % 4);
        var binary = window.atob(base64);
        var bytes = new Uint8Array(binary.length);
        for (var i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        return bytes.buffer;
    }

    function encodeBase64Url(value) {
        var bytes = new Uint8Array(value);
        var binary = '';
        for (var i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
        return window.btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
    }

    function serializeCredential(credential) {
        return {
            id: credential.id,
            rawId: encodeBase64Url(credential.rawId),
            type: credential.type,
            authenticatorAttachment: credential.authenticatorAttachment,
            response: {
                clientDataJSON: encodeBase64Url(credential.response.clientDataJSON),
                attestationObject: encodeBase64Url(credential.response.attestationObject),
                transports: credential.response.getTransports ? credential.response.getTransports() : []
            },
            clientExtensionResults: credential.getClientExtensionResults()
        };
    }

    function prepareOptions(publicKey) {
        publicKey.challenge = decodeBase64Url(publicKey.challenge);
        publicKey.user.id = decodeBase64Url(publicKey.user.id);
        (publicKey.excludeCredentials || []).forEach(function (item) {
            item.id = decodeBase64Url(item.id);
        });
        return publicKey;
    }

    form.addEventListener('submit', async function (event) {
        event.preventDefault();
        if (!form.reportValidity()) return;

        var terms = document.getElementById('terms-agree');
        if (terms && !terms.checked) {
            setStatus('Please accept the terms before continuing.', true);
            return;
        }
        if (!window.PublicKeyCredential || !navigator.credentials) {
            setStatus('This browser does not support passkeys. Try a current browser on HTTPS.', true);
            return;
        }

        var username = form.elements.username.value.trim();
        var email = form.elements.email.value.trim();
        if (submitButton) submitButton.disabled = true;

        try {
            await ensureDeviceAccountCapacity(form);
            setStatus('Preparing secure passkey registration…', false);
            var startResponse = await fetch('/api/webauthn/register/options', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    username: username,
                    email: email,
                    registration_path: window.location.pathname
                })
            });
            var startData = await startResponse.json();
            if (!startResponse.ok || !startData.success) {
                throw new Error(startData.message || 'Could not start passkey registration.');
            }

            setStatus('Use your device prompt, fingerprint, face unlock, PIN, or security key to create a passkey.', false);
            var credential = await navigator.credentials.create({
                publicKey: prepareOptions(startData.publicKey)
            });
            if (!credential) throw new Error('Passkey registration was cancelled.');

            var verifyResponse = await fetch('/api/webauthn/register/verify', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    ticket: startData.ticket,
                    credential: serializeCredential(credential)
                })
            });
            var verifyData = await verifyResponse.json();
            if (!verifyResponse.ok || !verifyData.success) {
                throw new Error(verifyData.message || 'Passkey verification failed.');
            }

            setStatus('Passkey verified. Saving your account…', false);
            var formData = new FormData(form);
            formData.set('webauthn_ticket', startData.ticket);
            var accountResponse = await fetch(form.action || window.location.pathname, {
                method: 'POST',
                body: formData,
                credentials: 'same-origin'
            });
            var contentType = accountResponse.headers.get('content-type') || '';
            if (contentType.indexOf('application/json') !== -1) {
                var accountData = await accountResponse.json();
                if (!accountResponse.ok || !accountData.success) {
                    throw new Error(accountData.message || 'Could not create your account.');
                }
                window.location.assign(accountData.redirect || '/profile');
            } else if (accountResponse.redirected) {
                window.location.assign(accountResponse.url);
            } else {
                throw new Error('Could not create your account. Check your details and try again.');
            }
        } catch (error) {
            setStatus(error.message || 'Passkey registration failed. Please try again.', true);
            if (submitButton) submitButton.disabled = false;
        }
    });
})();