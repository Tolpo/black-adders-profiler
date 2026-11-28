"""Optional Linux tray support on desktops with a StatusNotifier host."""

from functools import partial

from .branding import APP_ICON
from .i18n import tr


def _appindicator():
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, GLib, Gtk

        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as Indicator
        except (ImportError, ValueError):
            gi.require_version("AppIndicator3", "0.1")
            from gi.repository import AppIndicator3 as Indicator
    except (ImportError, ValueError) as error:
        raise OSError(tr("Oznamovací oblast na Linuxu vyžaduje GTK 3 a AppIndicator.",
                         "The Linux notification area requires GTK 3 and AppIndicator.")) from error

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
                               "org.freedesktop.DBus.Properties", "Get",
                               GLib.Variant("(ss)", ("org.kde.StatusNotifierWatcher", "IsStatusNotifierHostRegistered")),
                               None, Gio.DBusCallFlags.NO_AUTO_START, 750, None)
        host = result.get_child_value(0).get_variant().get_boolean()
    except GLib.Error as error:
        raise OSError(tr("Nepodařilo se připojit k oznamovací oblasti desktopu.",
                         "Could not connect to the desktop notification area.")) from error
    if not host:
        raise OSError(tr("Desktop nemá dostupnou oznamovací oblast StatusNotifier.",
                         "The desktop has no StatusNotifier notification area."))
    if not Gtk.init_check([])[0]:
        raise OSError(tr("GTK se nepodařilo připojit k desktopu.", "GTK could not connect to the desktop."))
    return Gtk, GLib, Indicator


class LinuxTray:
    """Expose the same tray actions through the desktop's AppIndicator menu."""

    def __init__(self, root, menu, choose, show, quit):
        self.root, self.menu, self.choose, self.show, self.quit = root, menu, choose, show, quit
        self._gtk, glib, self._api = _appindicator()
        self._context = glib.MainContext.default()
        self._entries = None
        self._widget = None
        self._event = None
        theme = self._gtk.IconTheme.get_default()
        icon = APP_ICON.stem if theme is not None and theme.has_icon(APP_ICON.stem) else "applications-games"
        self._indicator = self._api.Indicator.new("black-adders-profiler", icon,
                                                   self._api.IndicatorCategory.APPLICATION_STATUS)
        self._connected = False
        self._indicator.connect("connection-changed", self._connection_changed)
        self._refresh_menu()
        self._indicator.set_status(self._api.IndicatorStatus.ACTIVE)
        self._event = root.after(35, self._pump)

    def _connection_changed(self, _indicator, connected):
        if self._connected and not connected:
            self.root.after_idle(self.show)
        self._connected = connected

    @property
    def available(self):
        return self._connected

    def _pump(self):
        self._event = None
        for _ in range(24):
            if not self._context.pending():
                break
            self._context.iteration(False)
        if self._indicator is not None:
            self._event = self.root.after(35, self._pump)

    def _refresh_menu(self):
        entries = tuple(self.menu())
        if entries == self._entries:
            return
        self._entries = entries
        popup = self._gtk.Menu()
        self._add_item(popup, tr("Otevřít Black Adders Profiler", "Open Black Adders Profiler"), self.show)
        popup.append(self._gtk.SeparatorMenuItem())
        self._add_item(popup, tr("Profily", "Profiles"))
        if not entries:
            self._add_item(popup, tr("Žádný uložený profil", "No saved profiles"))
        for label, token, checked in entries:
            item = self._gtk.CheckMenuItem.new_with_label(" ".join(str(label).split())[:96])
            item.set_draw_as_radio(True)
            item.set_active(checked)
            item.connect("activate", lambda _item, token=token: self.root.after_idle(partial(self._select, token)))
            popup.append(item)
        popup.append(self._gtk.SeparatorMenuItem())
        self._add_item(popup, tr("Ukončit", "Quit"), self.quit)
        popup.show_all()
        previous, self._widget = self._widget, popup
        self._indicator.set_menu(popup)
        if previous is not None:
            previous.destroy()

    def _select(self, token):
        self._entries = None
        self.choose(token)
        if self._indicator is not None:
            self._refresh_menu()

    def _add_item(self, popup, label, action=None):
        item = self._gtk.MenuItem.new_with_label(label)
        if action is None:
            item.set_sensitive(False)
        else:
            item.connect("activate", lambda _item: self.root.after_idle(action))
        popup.append(item)

    def update_tooltip(self, text):
        if self._indicator is not None:
            self._indicator.set_title(str(text))
            self._refresh_menu()

    def close(self):
        if self._event is not None:
            self.root.after_cancel(self._event)
            self._event = None
        if self._indicator is not None:
            self._connected = False
            self._indicator.set_status(self._api.IndicatorStatus.PASSIVE)
            self._indicator = None
        if self._widget is not None:
            self._widget.destroy()
            self._widget = None
