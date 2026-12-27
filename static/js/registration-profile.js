(function () {
    var pictureInput = document.getElementById('profile-picture');
    var picturePreview = document.getElementById('picture-preview');

    if (pictureInput && picturePreview) {
        var initialPreview = picturePreview.innerHTML;
        pictureInput.addEventListener('change', function (event) {
            var file = event.target.files && event.target.files[0];
            if (!file) {
                picturePreview.style.backgroundImage = '';
                picturePreview.innerHTML = initialPreview;
                return;
            }
            if (!file.type || file.type.indexOf('image/') !== 0) return;

            var reader = new FileReader();
            reader.onload = function (loadEvent) {
                picturePreview.style.backgroundImage = 'url("' + loadEvent.target.result + '")';
                picturePreview.innerHTML = '';
            };
            reader.readAsDataURL(file);
        });
    }

    var locationInput = document.getElementById('location');
    var locationSwitch = document.getElementById('location-switch');
    var gpsButton = document.getElementById('gps-btn');

    if (!locationInput) return;

    function setGpsLoading(isLoading) {
        if (!gpsButton) return;
        gpsButton.disabled = isLoading;
        gpsButton.innerHTML = isLoading
            ? '<i class="fas fa-spinner fa-spin"></i>'
            : '<i class="fas fa-location-crosshairs"></i>';
    }

    function detectLocation() {
        if (!navigator.geolocation) {
            locationInput.placeholder = 'Location detection is not supported by this browser';
            if (locationSwitch) locationSwitch.checked = false;
            return;
        }

        locationInput.placeholder = 'Detecting location...';
        setGpsLoading(true);
        navigator.geolocation.getCurrentPosition(function (position) {
            var coordinates = 'format=json&lat=' + encodeURIComponent(position.coords.latitude) +
                '&lon=' + encodeURIComponent(position.coords.longitude) + '&zoom=10&addressdetails=1';
            fetch('https://nominatim.openstreetmap.org/reverse?' + coordinates)
                .then(function (response) {
                    if (!response.ok) throw new Error('Location lookup failed');
                    return response.json();
                })
                .then(function (data) {
                    var address = data && data.address;
                    if (!address) {
                        locationInput.placeholder = 'Could not detect location';
                        return;
                    }

                    var town = address.village || address.town || address.city ||
                        address.municipality || address.suburb || '';
                    var county = address.county || address.state_district || address.state || '';
                    locationInput.value = county && town ? county + ', ' + town : town || county || '';
                    locationInput.placeholder = locationInput.value
                        ? 'Location auto-filled'
                        : 'Could not detect location';
                })
                .catch(function () {
                    locationInput.placeholder = 'Error detecting location';
                })
                .then(function () {
                    setGpsLoading(false);
                });
        }, function (error) {
            if (error.code === 1) {
                locationInput.placeholder = 'Allow location access in your browser to detect location';
            } else if (error.code === 3) {
                locationInput.placeholder = 'Location request timed out';
            } else {
                locationInput.placeholder = 'Location is unavailable';
            }
            if (locationSwitch) locationSwitch.checked = false;
            setGpsLoading(false);
        }, {
            enableHighAccuracy: true,
            timeout: 10000,
            maximumAge: 0
        });
    }

    if (locationSwitch) {
        locationSwitch.addEventListener('change', function () {
            if (this.checked) {
                detectLocation();
            } else {
                locationInput.value = '';
                locationInput.placeholder = 'Enter your location';
            }
        });
    }

    if (gpsButton) gpsButton.addEventListener('click', detectLocation);
})();