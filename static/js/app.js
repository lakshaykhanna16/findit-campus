// Get the HTML elements
const imageInput = document.querySelector('#item-image');
const imagePreview = document.querySelector('#image-preview');
const imageMessage = document.querySelector('#image-message');
const removeButton = document.querySelector('#remove-image');

if (imageInput && imagePreview && imageMessage && removeButton) {
    // When the user chooses an image
    imageInput.addEventListener('change', function() {

        const file = imageInput.files[0];

        if (file) {

            // Create a temporary URL for the image
            const imageURL = URL.createObjectURL(file);

            // Show the image preview
            imagePreview.src = imageURL;
            imagePreview.style.display = 'block';

            // Update the message
            imageMessage.textContent = 'Image added ✓';

            // Hide the file input so the user can't choose another image.
            imageInput.style.display = 'none';

            // Show the remove button
            removeButton.style.display = 'block';
        }

    });

    // When the user clicks Remove image
    removeButton.addEventListener('click', function() {

        // Clear the selected file
        imageInput.value = '';

        // Hide the preview
        imagePreview.src = '';
        imagePreview.style.display = 'none';

        // Reset the message
        imageMessage.textContent = 'No image selected';

        // Show the file input again so the user can choose a new image
        imageInput.style.display = 'block';

        // Hide the remove button
        removeButton.style.display = 'none';

    });
}

document.querySelectorAll('[data-profile-menu]').forEach((profileMenu) => {
    const toggle = profileMenu.querySelector('.profile-menu-trigger');
    const dropdown = profileMenu.querySelector('.profile-dropdown');

    if (!toggle || !dropdown) {
        return;
    }

    const closeMenu = () => {
        dropdown.hidden = true;
        toggle.setAttribute('aria-expanded', 'false');
    };

    toggle.addEventListener('click', () => {
        const isOpen = toggle.getAttribute('aria-expanded') === 'true';
        dropdown.hidden = isOpen;
        toggle.setAttribute('aria-expanded', String(!isOpen));
    });

    document.addEventListener('click', (event) => {
        if (!profileMenu.contains(event.target)) {
            closeMenu();
        }
    });

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') {
            closeMenu();
            toggle.focus();
        }
    });
});

const browseFilterForm = document.querySelector('[data-browse-filter-form]');
if (browseFilterForm) {
    const statusInput = browseFilterForm.querySelector('input[name="status"]');

    browseFilterForm.querySelectorAll('.status-filter').forEach((button) => {
        button.addEventListener('click', () => {
            statusInput.value = button.dataset.status;
            browseFilterForm.requestSubmit();
        });
    });

    browseFilterForm.querySelectorAll('select').forEach((select) => {
        select.addEventListener('change', () => browseFilterForm.requestSubmit());
    });
}

document.querySelectorAll('[data-handover-form]').forEach((form) => {
    form.addEventListener('submit', () => {
        const submitButton = form.querySelector('[data-handover-submit]');
        if (submitButton) {
            submitButton.disabled = true;
            submitButton.textContent = 'Verifying...';
        }
    });
});

document.querySelectorAll('[data-handover-regenerate]').forEach((form) => {
    form.addEventListener('submit', (event) => {
        if (!window.confirm('Regenerate this handover code? Any previous code will stop working.')) {
            event.preventDefault();
            return;
        }

        const submitButton = form.querySelector('[data-regenerate-submit]');
        if (submitButton) {
            submitButton.disabled = true;
            submitButton.textContent = 'Regenerating...';
        }
    });
});