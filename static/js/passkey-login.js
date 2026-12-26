(function () {
    var button = document.getElementById('passkey-sign-in');
    var status = document.getElementById('passkey-login-status');
    if (!button || !status) return;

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
                authenticatorData: encodeBase64Url(credential.response.authenticatorData),
                signature: encodeBase64Url(credential.response.signature),
                userHandle: credential.response.userHandle ? encodeBase64Url(credential.response.userHandle) : null
            },
            clientExtensionResults: credential.getClientExtensionResults()
        };
    }

    button.addEventListener('click', async function () {
        if (!window.PublicKeyCredential || !navigator.credentials) {
            status.textContent = 'This browser does not support passkeys. Use your email and password instead.';
            return;
        }

        button.disabled = true;
        status.textContent = 'Preparing passkey sign-in…';
        try {
            var optionsResponse = await fetch('/api/webauthn/authentication/options', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: '{}'
            });
            var optionsData = await optionsResponse.json();
            if (!optionsResponse.ok || !optionsData.success) {
                throw new Error(optionsData.message || 'Could not start passkey sign-in.');
            }

            var publicKey = optionsData.publicKey;
            publicKey.challenge = decodeBase64Url(publicKey.challenge);
            (publicKey.allowCredentials || []).forEach(function (item) {
                item.id = decodeBase64Url(item.id);
            });
            status.textContent = 'Choose a saved CURYENT passkey on your device.';
            var credential = await navigator.credentials.get({ publicKey: publicKey });
            if (!credential) throw new Error('Passkey sign-in was cancelled.');

            var verifyResponse = await fetch('/api/webauthn/authentication/verify', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ticket: optionsData.ticket, credential: serializeCredential(credential) })
            });
            var verifyData = await verifyResponse.json();
            if (!verifyResponse.ok || !verifyData.success) {
                throw new Error(verifyData.message || 'Passkey sign-in failed.');
            }
            window.location.assign(verifyData.redirect || '/');
        } catch (error) {
            status.textContent = error.message || 'Passkey sign-in failed. Please try again.';
            button.disabled = false;
        }
    });
})();