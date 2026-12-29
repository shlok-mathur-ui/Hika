// Hika's desktop add-on for GNOME: notices when Alt is held on its own, in any app.
// It only looks at whether Alt, Ctrl, Shift and Super are down. It never sees other keys.
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const M = Clutter.ModifierType;
const ALT = M.MOD1_MASK;
const OTHERS = M.SHIFT_MASK | M.CONTROL_MASK | M.MOD4_MASK | M.SUPER_MASK | M.META_MASK;
const BUTTONS = M.BUTTON1_MASK | M.BUTTON2_MASK | M.BUTTON3_MASK;
const HOLD = 350;              // a quick Alt, or Alt+Tab, is not a wish to talk

export default class HoldToTalk extends Extension {
    enable() {
        this._socket = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'hika-hold.sock']);
        this._keymap = Clutter.get_default_backend().get_default_seat().get_keymap();
        this._changed = this._keymap.connect('state-changed', () => this._look());
    }

    disable() {
        this._end('cancel');
        this._keymap.disconnect(this._changed);
        this._keymap = null;
    }

    // 'alone' while only Alt is down, 'mixed' with another key, 'none' without Alt
    _alt() {
        const keys = global.get_pointer()[2];
        return !(keys & ALT) ? 'none' : keys & OTHERS ? 'mixed' : 'alone';
    }

    _look() {
        const alt = this._alt();
        if (alt === 'alone') {
            if (!this._wait && !this._talk)
                this._wait = GLib.timeout_add(GLib.PRIORITY_DEFAULT, HOLD, () => {
                    this._wait = 0;
                    if (this._alt() === 'alone' && this._free())
                        this._begin();
                    return GLib.SOURCE_REMOVE;
                });
        } else {
            this._end(alt === 'none' ? 'up' : 'cancel');
        }
    }

    // Not while a mouse button is down (moving a window) or the Alt+Tab list is open.
    _free() {
        return !(global.get_pointer()[2] & BUTTONS) && Main.modalCount === 0;
    }

    _begin() {
        const talk = this._talk = {over: '', link: null, watch: 0};
        const window = global.display.focus_window;
        talk.watch = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 100, () => {
            if (this._free() && global.display.focus_window === window)
                return GLib.SOURCE_CONTINUE;
            talk.watch = 0;
            this._end('cancel');
            return GLib.SOURCE_REMOVE;
        });
        new Gio.SocketClient().connect_async(Gio.UnixSocketAddress.new(this._socket), null, (client, done) => {
            try {
                talk.link = client.connect_finish(done);
            } catch {
                return;                        // Hika is closed
            }
            this._say(talk, 'down');
            if (talk.over) {                   // let go before the link was there
                this._say(talk, talk.over);
                return;
            }
            const lines = new Gio.DataInputStream({base_stream: talk.link.get_input_stream()});
            lines.read_line_async(GLib.PRIORITY_DEFAULT, null, (stream, got) => {
                try {
                    if (stream.read_line_finish(got)[0] && !talk.over)
                        this._show();
                } catch {
                    // Hika closed meanwhile
                }
            });
        });
    }

    _end(how) {
        if (this._wait)
            GLib.source_remove(this._wait);
        this._wait = 0;
        const talk = this._talk;
        if (!talk)
            return;
        this._talk = null;
        talk.over = how;
        if (talk.watch)
            GLib.source_remove(talk.watch);
        if (talk.link)
            this._say(talk, how);
        this._note?.destroy();
        this._note = null;
    }

    _say(talk, word) {
        try {
            talk.link.get_output_stream().write_all(`${word}\n`, null);
            if (word !== 'down')
                talk.link.get_socket().shutdown(false, true);
        } catch {
            // Hika closed meanwhile
        }
    }

    // Shown once the microphone is really open, so no first word is lost.
    _show() {
        this._note?.destroy();
        const screen = Main.layoutManager.primaryMonitor;
        this._note = new St.Label({
            text: 'Hika is listening. Let go when you’re done.',
            style: 'background: rgba(18,20,34,.92); color: #fff; border-radius: 22px; padding: 11px 22px; font-size: 15px;',
        });
        Main.layoutManager.addTopChrome(this._note, {affectsInputRegion: false});
        const [, wide] = this._note.get_preferred_width(-1);
        this._note.set_position(Math.round(screen.x + (screen.width - wide) / 2), screen.y + screen.height - 110);
    }
}
