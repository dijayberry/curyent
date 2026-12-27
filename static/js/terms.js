(function () {
    'use strict';

    var modal = document.getElementById('termsModal');
    var terms = document.getElementById('terms-content');
    var acceptButton = document.getElementById('termsModalAccept');
    var downloadButton = document.getElementById('termsDownload');
    var printButton = document.getElementById('termsPrint');
    var agreementCheckbox = document.getElementById('terms-agree');

    if (!modal) return;

    if (acceptButton) {
        acceptButton.addEventListener('click', function () {
            if (agreementCheckbox) {
                agreementCheckbox.checked = true;
                agreementCheckbox.dispatchEvent(new Event('change', { bubbles: true }));
                agreementCheckbox.focus();
            }
            modal.classList.remove('show');
        });
    }

    if (downloadButton && terms) {
        downloadButton.addEventListener('click', function () {
            var documentText = 'CURYENT TERMS & CONDITIONS\nLast updated: 27 December 2026\n\n' + terms.innerText.trim();
            var file = new Blob([documentText], { type: 'text/plain;charset=utf-8' });
            var downloadUrl = URL.createObjectURL(file);
            var link = document.createElement('a');
            link.href = downloadUrl;
            link.download = 'CURYENT_Terms_and_Conditions.txt';
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.setTimeout(function () { URL.revokeObjectURL(downloadUrl); }, 1000);
        });
    }

    if (printButton) {
        printButton.addEventListener('click', function () {
            window.print();
        });
    }
})();