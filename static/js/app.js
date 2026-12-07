/**
 * Funcionalidad principal del sistema de Asignación Académica.
 * - Sidebar toggle para responsive
 * - Auto-dismiss de alertas
 * - Confirmación antes de eliminar
 */
document.addEventListener('DOMContentLoaded', function() {
    // === SIDEBAR TOGGLE (Responsive) ===
    const sidebarToggle = document.getElementById('sidebar-toggle');
    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('sidebar-overlay');

    if (sidebarToggle && sidebar) {
        sidebarToggle.addEventListener('click', function() {
            sidebar.classList.toggle('show');
            if (overlay) overlay.classList.toggle('show');
        });
    }

    if (overlay) {
        overlay.addEventListener('click', function() {
            sidebar.classList.remove('show');
            overlay.classList.remove('show');
        });
    }

    // === AUTO-DISMISS ALERTS (solo mensajes flash) ===
    const alerts = document.querySelectorAll('.messages-container .alert-dismissible');
    alerts.forEach(function(alert) {
        setTimeout(function() {
            alert.style.transition = 'opacity 0.5s ease, transform 0.5s ease';
            alert.style.opacity = '0';
            alert.style.transform = 'translateY(-10px)';
            setTimeout(function() { alert.remove(); }, 500);
        }, 6000);
    });

    // === CONFIRM DELETE ===
    const deleteButtons = document.querySelectorAll('[data-confirm-delete]');
    deleteButtons.forEach(function(btn) {
        btn.addEventListener('click', function(e) {
            const name = btn.getAttribute('data-confirm-delete');
            if (!confirm('¿Está seguro que desea eliminar "' + name + '"? Esta acción no se puede deshacer.')) {
                e.preventDefault();
            }
        });
    });
});
