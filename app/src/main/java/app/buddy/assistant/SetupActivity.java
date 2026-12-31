package app.buddy.assistant;

import android.app.Dialog;
import android.content.ClipData;
import android.content.Context;
import android.content.ContentValues;
import android.content.ClipboardManager;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.Environment;
import android.provider.Settings;
import android.provider.MediaStore;
import java.net.HttpURLConnection;
import java.net.URL;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.ArrayList;
import java.util.List;

import static app.buddy.assistant.Ui.*;

/**
 * Settings: a menu (the setup card, then one row per page) and, with the extra "page", one of its pages: agents and
 * models, bubble and chat, voice, safety and approvals, background and automation, tools and connections,
 * appearance, backup and about. One long screen of everything had become hard to find anything on.
 */
public class SetupActivity extends Screen implements Account.Listener, RemoteSession.Listener,
        CodexRemote.Listener, Browser.Listener, Connections.Listener {
    private ScrollView scroll;
    private LinearLayout list;
    /** Setup card open state; null = automatic (open until all steps are done). */
    private Boolean setupOpen;
    /** The page shown (see pages()); null: the menu. */
    private String page;
    private long controlDiagnosticsGeneration;
    private LinearLayout controlPortsView;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        page = getIntent().getStringExtra("page");
        build();
    }

    private void build() {
        LinearLayout root = column(this);
        root.setBackgroundColor(BG);
        root.setFitsSystemWindows(true);
        if (page != null) { // a page: Back and its name on top, no tabs below
            LinearLayout top = row(this);
            top.setGravity(Gravity.CENTER_VERTICAL);
            top.setPaddingRelative(dp(this, 4), dp(this, 4), dp(this, 16), dp(this, 4));
            android.widget.ImageButton back = iconButton(this, R.drawable.ms_arrow_back, getString(R.string.perms_back));
            back.setLayoutParams(new LinearLayout.LayoutParams(dp(this, 44), dp(this, 44)));
            back.setOnClickListener(v -> finish());
            top.addView(back);
            TextView t = title(this, pageTitle(), 18);
            t.setPaddingRelative(dp(this, 6), 0, 0, 0);
            top.addView(t, weight1());
            root.addView(top, full());
        }
        scroll = new ScrollView(this);
        list = column(this);
        list.setPaddingRelative(0, dp(this, 12), 0, dp(this, 24));
        scroll.addView(list);
        root.addView(scroll, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));
        if (page == null) root.addView(bottomNav(this, NAV_SETTINGS, ChatHub.get(this).runningCount()), full());
        setContentView(root);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (isFinishing()) return;
        Account.addListener(this);
        if (GitHub.login == null && Linux.installed(this)) GitHub.refresh(this); // for the GitHub row, next time it's drawn
        RemoteSession.addListener(this);
        CodexRemote.addListener(this);
        Browser.addListener(this);
        Connections.addListener(this);
        Account.CLAUDE.refresh(this);
        Account.CODEX.refresh(this);
        Account.OPENCODE.refresh(this);
        Account.AGY.refresh(this);
        Account.GROK.refresh(this);
        Account.COPILOT.refresh(this);
        Account.PI.refresh(this);
        render();
    }

    @Override
    protected void onPause() {
        Account.removeListener(this);
        RemoteSession.removeListener(this);
        CodexRemote.removeListener(this);
        Browser.removeListener(this);
        Connections.removeListener(this);
        super.onPause();
    }

    @Override
    public void onRemoteChanged() {
        if ("tools".equals(page) && !isFinishing() && !isDestroyed()) render();
    }

    @Override
    public void onCodexRemoteChanged() {
        if ("tools".equals(page) && !isFinishing() && !isDestroyed()) render();
    }

    /** The browser's state as last shown: its tabs change often, and only the state matters here. */
    private String browserShown;

    @Override
    public void onBrowserChanged() {
        String now = Browser.state + Browser.detail;
        // (only the page that shows the browser: on the others nothing of it is drawn, and browserShown stays unset)
        if (!"background".equals(page) || now.equals(browserShown) || isFinishing() || isDestroyed()) return;
        render();
    }

    /** A connection's check ended or OpenRouter said its balance: the Agents and models page shows both. */
    @Override
    public void onConnectionsChanged() {
        if ("agents".equals(page) && !isFinishing() && !isDestroyed()) render();
    }

    @Override
    public void onAccountChanged() {
        if (!isFinishing() && !isDestroyed()) render();
    }

    /** Appearance changed on this screen: restyle everything in place, keeping the scroll position. */
    private static final int REQ_FACE = 1;

    private void pickFace() {
        try {
            startActivityForResult(new Intent(Intent.ACTION_GET_CONTENT).setType("image/*")
                    .addCategory(Intent.CATEGORY_OPENABLE), REQ_FACE);
        } catch (android.content.ActivityNotFoundException e) {
            Toast.makeText(this, R.string.chat_no_app_for_action, Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code, result, data);
        if (code != REQ_FACE || result != RESULT_OK || data == null || data.getData() == null) return;
        Uri uri = data.getData();
        new Thread(() -> {
            boolean ok, big = false;
            try {
                big = Face.save(this, uri);
                ok = true;
            } catch (Exception e) {
                ok = false;
            }
            final boolean saved = ok, tooBig = big;
            runOnUiThread(() -> {
                if (!saved) {
                    Toast.makeText(this, R.string.setup_face_unreadable, Toast.LENGTH_LONG).show();
                    return;
                }
                if (tooBig) Toast.makeText(this, R.string.setup_face_too_big, Toast.LENGTH_LONG).show();
                Prefs.setFace(this, "picture");
                faceChanged();
            });
        }).start();
    }

    /** The bubble, and these settings, show the face just picked. */
    private void faceChanged() {
        BuddyService svc = BuddyService.get();
        if (svc != null) svc.applyFace();
        if (!isFinishing() && !isDestroyed()) render();
    }

    private void themeChanged() {
        Theme.changed(this);
        rethemed();
        int y = scroll.getScrollY();
        build();
        render();
        scroll.post(() -> scroll.scrollTo(0, y));
    }

    private static final class Step {
        String title, body, action, action2;
        Boolean done;
        View.OnClickListener l, l2;
    }

    private void render() {
        if (isFinishing() || isDestroyed()) return;
        list.removeAllViews();
        if (page == null) {
            menu();
            return;
        }
        switch (page) {
            case "agents":
                agentSection();
                break;
            case "bubble":
                bubbleSection();
                break;
            case "voice":
                voiceSection();
                readAloudSection();
                break;
            case "safety":
                safetySection();
                break;
            case "background":
                automationSection();
                browserSection();
                break;
            case "tools":
                connectionsSection();
                phoneToolsSection();
                remoteSection();
                break;
            case "control":
                controlSection();
                break;
            case "appearance":
                appearanceSection();
                break;
            default: // "about"
                aboutSection();
                footer();
                break;
        }
    }

    /** {page, icon, title, what is on it}: the Settings menu, in its order. */
    private Object[][] pages() {
        return new Object[][]{
                {"agents", R.drawable.ms_auto_awesome, R.string.settings_agents, R.string.settings_agents_sub},
                {"bubble", R.drawable.ms_chat_bubble, R.string.settings_bubble, R.string.settings_bubble_sub},
                {"voice", R.drawable.ms_mic, R.string.setup_voice, R.string.settings_voice_sub},
                {"safety", R.drawable.ms_shield_person, R.string.settings_safety, R.string.settings_safety_sub},
                {"background", R.drawable.ms_layers, R.string.settings_background, R.string.settings_background_sub},
                {"tools", R.drawable.ms_terminal, R.string.settings_tools, R.string.settings_tools_sub},
                {"control", R.drawable.ms_terminal, R.string.settings_control, R.string.settings_control_sub},
                {"appearance", R.drawable.ms_image, R.string.setup_appearance, R.string.settings_appearance_sub},
                {"about", R.drawable.ms_backup, R.string.settings_about, R.string.settings_about_sub},
        };
    }

    private String pageTitle() {
        for (Object[] p : pages()) if (p[0].equals(page)) return getString((Integer) p[2]);
        return getString(R.string.setup_settings_title);
    }

    /** The first screen: the setup card, then one row per page. */
    private void menu() {
        LinearLayout head = column(this);
        head.setPaddingRelative(dp(this, 20), dp(this, 8), dp(this, 20), dp(this, 4));
        TextView big = largeTitle(this, getString(R.string.setup_settings_title));
        big.setPaddingRelative(0, dp(this, 12), 0, 0);
        head.addView(big);
        TextView sub = text(this, getString(R.string.setup_settings_subtitle), 14, TEXT2);
        sub.setPaddingRelative(0, dp(this, 4), 0, 0);
        head.addView(sub);
        list.addView(head, full());
        setupSection();
        LinearLayout m = card();
        boolean first = true;
        for (Object[] p : pages()) {
            if (!first) m.addView(divider(), lineParams());
            first = false;
            final String id = (String) p[0];
            // (not navRow: what is on the page takes two lines, in the text's own font)
            LinearLayout r = row(this);
            r.setGravity(Gravity.CENTER_VERTICAL);
            r.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 12), dp(this, 14));
            r.setBackgroundResource(ripple(this, false));
            FrameLayout ic = new FrameLayout(this);
            ic.setBackground(rounded(this, CARD2, 12));
            ic.addView(icon(this, (Integer) p[1], MUTED, 22), new FrameLayout.LayoutParams(dp(this, 22), dp(this, 22), Gravity.CENTER));
            r.addView(ic, new LinearLayout.LayoutParams(dp(this, 40), dp(this, 40)));
            LinearLayout t = column(this);
            t.setPaddingRelative(dp(this, 14), 0, dp(this, 8), 0);
            t.addView(title(this, getString((Integer) p[2]), 16));
            TextView what = text(this, getString((Integer) p[3]), 13, MUTED);
            what.setMaxLines(2);
            what.setEllipsize(android.text.TextUtils.TruncateAt.END);
            what.setPaddingRelative(0, dp(this, 2), 0, 0);
            t.addView(what);
            r.addView(t, weight1());
            r.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 22));
            r.setOnClickListener(v -> startActivity(new Intent(this, SetupActivity.class).putExtra("page", id)));
            m.addView(r, full());
        }
        addCard(m);
        footer();
    }

    /** The setup card: what is still to do before Buddy works, or that all of it is done. */
    private void setupSection() {
        boolean a11y = SetupState.accessibilityEnabled(this);
        String backend = Prefs.backend(this);
        Account acc = Account.of(backend);
        Step[] steps = new Step[5];

        String a11yText = getString(R.string.setup_step_a11y_body);
        if (!a11y && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            a11yText += "\n\n" + getString(R.string.setup_step_a11y_restricted);
        }
        steps[0] = step(getString(R.string.setup_step_a11y_title), a11yText, a11y,
                a11y ? null : getString(R.string.setup_open_settings), v -> openAccessibilitySettings(this),
                a11y || Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ? null : getString(R.string.setup_app_info),
                v -> openAppInfo(getPackageName()));

        boolean installed = SetupState.installed(this, backend);
        boolean signed = SetupState.signedIn(this, backend);
        String signText = acc.opencode()
                ? getString(signed ? R.string.setup_step_signin_opencode_done : R.string.setup_step_signin_opencode)
                : signed ? (acc.email.isEmpty() ? getString(R.string.setup_step_signin_done)
                : getString(R.string.setup_step_signin_done_email, acc.email))
                : getString(acc.claude() ? R.string.setup_step_signin_claude : acc.grok() ? R.string.setup_step_signin_grok
                : acc.copilot() ? R.string.setup_step_signin_copilot : acc.pi() ? R.string.setup_step_signin_pi
                : R.string.setup_step_signin_codex);
        // Claude Code, Codex and Pi also run on a service saved in Buddy
        // a saved one this agent can't use: say so, and offer the agent that can
        Providers.P misfit = !signed && (acc.claude() || "codex".equals(backend)) ? Providers.mismatch(backend) : null;
        java.util.List<String> keyAgents = new java.util.ArrayList<>();
        if (misfit != null) {
            java.util.List<String> keys = new java.util.ArrayList<>(), fit = new java.util.ArrayList<>();
            for (Providers.P k : Providers.all()) if (!OnPhone.ID.equals(k.id)) keys.add(k.name);
            for (Account a : Account.ALL) {
                if (!Providers.forAgent(a.agent).isEmpty()) {
                    keyAgents.add(a.agent);
                    fit.add(a.name());
                }
            }
            signText += "\n\n" + getString(R.string.setup_step_signin_key_mismatch, acc.name(),
                    android.text.TextUtils.join(", ", keys), android.text.TextUtils.join(", ", fit));
        } else if (!signed && (acc.claude() || "codex".equals(backend) || acc.pi())) {
            signText += "\n\n" + getString(R.string.setup_step_signin_api_key);
        }
        // the default agent isn't signed in, but others are: making one of them the default is enough
        java.util.List<String> ready = new java.util.ArrayList<>();
        for (Account a : Account.ALL) if (!a.agent.equals(backend) && SetupState.signedIn(this, a.agent)) ready.add(a.agent);
        if (!signed && !ready.isEmpty() && misfit == null) {
            java.util.List<String> names = new java.util.ArrayList<>();
            for (String r : ready) names.add(Account.nameOf(r));
            signText += "\n\n" + getString(R.string.setup_step_signin_others, acc.name(), android.text.TextUtils.join(", ", names));
        }
        // no key and no other agent ready: OpenCode's free models need no account at all
        boolean offerFree = !signed && misfit == null && ready.isEmpty() && !acc.opencode();
        if (offerFree) signText += "\n\n" + getString(R.string.setup_step_signin_free);
        // what can answer instead: the agents already ready, and those that can use the saved key
        java.util.List<String> choices = new java.util.ArrayList<>(signed ? new java.util.ArrayList<String>() : ready);
        for (String a : keyAgents) if (!choices.contains(a)) choices.add(a);
        if (offerFree) choices.add("opencode");
        steps[2] = step(getString(R.string.setup_step_signin_title), signText,
                installed ? signed : null, installed && !signed ? getString(R.string.setup_sign_in) : null,
                v -> openAgent(backend),
                choices.isEmpty() ? null : choices.size() == 1 ? getString(R.string.setup_use_agent, Account.nameOf(choices.get(0)))
                        : getString(R.string.setup_switch_default),
                v -> {
                    if (choices.size() == 1) useInstead(choices.get(0), misfit);
                    else switchDefaultSheet(choices, misfit);
                });

        // a saved key or server the default agent can't use: say so already here, with the agent that can, so nobody
        // installs an agent they then can't use with it
        String installText = installed ? getString(R.string.setup_step_install_done, acc.name())
                : acc.step == Account.Step.INSTALLING ? acc.detail
                : Ui.downloadNote(this, getString(acc.claude() ? R.string.setup_step_install_claude : acc.opencode()
                ? R.string.setup_step_install_opencode : acc.grok() ? R.string.setup_step_install_grok
                : acc.copilot() ? R.string.setup_step_install_copilot : acc.pi() ? R.string.setup_step_install_pi
                : R.string.setup_step_install_codex, acc.name()));
        boolean offerOther = !installed && misfit != null && !keyAgents.isEmpty() && acc.step != Account.Step.INSTALLING;
        if (offerOther) {
            java.util.List<String> keys = new java.util.ArrayList<>(), fit = new java.util.ArrayList<>();
            for (Providers.P k : Providers.all()) if (!OnPhone.ID.equals(k.id)) keys.add(k.name);
            for (String a : keyAgents) fit.add(Account.nameOf(a));
            installText += "\n\n" + getString(R.string.setup_step_signin_key_mismatch, acc.name(),
                    android.text.TextUtils.join(", ", keys), android.text.TextUtils.join(", ", fit));
        }
        steps[1] = step(getString(R.string.setup_step_install_title, acc.name()), installText,
                installed, installed || acc.step == Account.Step.INSTALLING ? null : getString(R.string.setup_install),
                v -> openAgent(backend),
                !offerOther ? null : keyAgents.size() == 1 ? getString(R.string.setup_use_agent, Account.nameOf(keyAgents.get(0)))
                        : getString(R.string.setup_switch_default),
                v -> {
                    if (keyAgents.size() == 1) useInstead(keyAgents.get(0), misfit);
                    else switchDefaultSheet(keyAgents, misfit);
                });

        boolean buddyBg = SetupState.batteryOk(this);
        steps[3] = step(getString(R.string.setup_step_background_title), getString(buddyBg
                        ? R.string.setup_step_background_done : R.string.setup_step_background_body),
                buddyBg, buddyBg ? null : getString(R.string.setup_allow), v -> startActivity(new Intent(
                        Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + getPackageName()))),
                null, null);

        boolean replied = Prefs.hadReply(this);
        steps[4] = step(getString(R.string.setup_step_try_title), getString(replied ? R.string.setup_step_try_done
                        : a11y && signed ? R.string.setup_step_try_body : R.string.setup_step_try_wait),
                replied ? Boolean.TRUE : null, null, null, null, null);
        setupCard(steps);

    }

    /** Appearance: light or dark, the accent, the surface, Buddy's look. */
    private void controlSection() {
        TextView intro = text(this, getString(R.string.control_intro), 14, TEXT2);
        intro.setPaddingRelative(dp(this, 20), dp(this, 4), dp(this, 20), dp(this, 12));
        list.addView(intro, full());

        LinearLayout actions = card();
        addControlButton(actions, R.string.control_auto_setup, true, this::autoSetup);
        addControlButton(actions, R.string.control_start_all, false, this::startAll);
        addControlButton(actions, R.string.control_stop_all, false, this::stopAll);
        addControlButton(actions, R.string.control_check, false, () -> {
            render();
            Toast.makeText(this, R.string.control_check, Toast.LENGTH_SHORT).show();
        });
        addControlButton(actions, R.string.control_diagnostics, false, this::showControlDiagnostics);
        addCard(actions);

        BuddyService service = BuddyService.get();
        LinearLayout status = card();
        addControlStatus(status, getString(R.string.control_service),
                service == null ? getString(R.string.control_state_stopped) : getString(R.string.control_state_active),
                service != null);
        addControlStatus(status, getString(R.string.control_linux),
                Linux.installed(this) ? getString(R.string.control_state_active) : getString(R.string.control_state_stopped),
                Linux.installed(this));
        boolean chatgpt = SetupState.planSignedIn(this, "codex");
        addControlStatus(status, getString(R.string.control_chatgpt),
                chatgpt ? getString(R.string.control_state_active) : getString(R.string.control_state_off), chatgpt);
        boolean token = Prefs.token(this) != null && !Prefs.token(this).trim().isEmpty();
        addControlStatus(status, getString(R.string.control_mcp_auth),
                token ? getString(R.string.control_state_active) : getString(R.string.control_state_error), token);
        addCard(status);
        openAiTunnelSection();

        LinearLayout ports = card();
        controlPortsView = ports;
        addControlStatus(ports, "Сетевые службы", "Проверка в фоне…", false);
        addCard(ports);
        final long generation = ++controlDiagnosticsGeneration;
        final Context app = getApplicationContext();
        new Thread(() -> {
            List<BuddyNetworkDiagnostics.PortStatus> results = BuddyNetworkDiagnostics.inspect(app);
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed() || !"control".equals(page)
                        || generation != controlDiagnosticsGeneration || controlPortsView != ports) return;
                ports.removeAllViews();
                for (BuddyNetworkDiagnostics.PortStatus p : results) {
                    if (ports.getChildCount() > 0) ports.addView(divider(), lineParams());
                    String state = controlStateText(p.state);
                    String value = getString(R.string.control_port_value, p.port, state);
                    if (!p.detail.isEmpty()) value += " · " + p.detail;
                    addControlStatus(ports, getString(p.label), value,
                            p.state == BuddyNetworkDiagnostics.State.ACTIVE);
                }
            });
        }, "buddy-control-diagnostics").start();
    }

    /** OpenAI's official Secure MCP Tunnel is an optional section inside the existing Control Center. */
    private void openAiTunnelSection() {
        LinearLayout tunnel = card();
        addControlStatus(tunnel, "OpenAI Secure MCP Tunnel", OpenAiTunnel.state(this), OpenAiTunnel.running());
        TextView info = text(this,
                "Uses the existing OpenAI tunnel and Buddy's local MCP on 127.0.0.1:8765. The runtime API key is separate from the Tunnel ID and Buddy MCP token.",
                12, MUTED);
        info.setPaddingRelative(dp(this, 16), dp(this, 4), dp(this, 16), dp(this, 10));
        tunnel.addView(info, full());

        Button configure = button(this, OpenAiTunnel.configured(this) ? "Change runtime API key" : "Add runtime API key", false);
        configure.setOnClickListener(v -> configureOpenAiTunnel());
        LinearLayout.LayoutParams lp = full();
        lp.setMargins(dp(this, 12), dp(this, 5), dp(this, 12), dp(this, 5));
        tunnel.addView(configure, lp);

        Button start = button(this, "Start OpenAI Tunnel", true);
        start.setOnClickListener(v -> startOpenAiTunnelFromControl());
        lp = full();
        lp.setMargins(dp(this, 12), dp(this, 5), dp(this, 12), dp(this, 5));
        tunnel.addView(start, lp);

        Button stop = button(this, "Stop OpenAI Tunnel", false);
        stop.setOnClickListener(v -> {
            OpenAiTunnel.stop();
            render();
        });
        lp = full();
        lp.setMargins(dp(this, 12), dp(this, 5), dp(this, 12), dp(this, 5));
        tunnel.addView(stop, lp);
        addCard(tunnel);
    }

    private void configureOpenAiTunnel() {
        LinearLayout content = column(this);
        content.setPaddingRelative(dp(this, 20), dp(this, 8), dp(this, 20), dp(this, 4));
        content.addView(title(this, "OpenAI runtime API key", 18));
        content.addView(text(this,
                "Enter the runtime key with Tunnels Read + Use permission. Do not enter an admin key, your Tunnel ID, or Buddy's MCP token.",
                13, MUTED), topGap(8));
        final android.widget.EditText key = new android.widget.EditText(this);
        key.setSingleLine(true);
        key.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
                | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        key.setHint("sk-…");
        key.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        key.setTextColor(TEXT);
        key.setHintTextColor(MUTED);
        content.addView(key, full());
        new android.app.AlertDialog.Builder(this)
                .setTitle("Configure OpenAI Secure MCP Tunnel")
                .setView(content)
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton("Save and connect", (dialog, which) -> {
                    try {
                        OpenAiTunnel.configure(this, key.getText().toString());
                        startOpenAiTunnelFromControl();
                    } catch (Exception error) {
                        Toast.makeText(this, "Could not save tunnel key: " + error.getMessage(), Toast.LENGTH_LONG).show();
                    }
                })
                .show();
    }

    private void startOpenAiTunnelFromControl() {
        OpenAiTunnel.start(this, (ready, message) -> runOnUiThread(() -> {
            if (isFinishing() || isDestroyed()) return;
            Toast.makeText(this, message, Toast.LENGTH_LONG).show();
            render();
        }));
    }

    private void addControlButton(LinearLayout parent, int label, boolean primary, Runnable action) {
        Button b = button(this, getString(label), primary);
        b.setOnClickListener(v -> action.run());
        LinearLayout.LayoutParams lp = full();
        lp.setMargins(dp(this, 12), dp(this, 5), dp(this, 12), dp(this, 5));
        parent.addView(b, lp);
    }

    private void addControlStatus(LinearLayout parent, String label, String value, boolean active) {
        LinearLayout r = row(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPaddingRelative(dp(this, 16), dp(this, 11), dp(this, 16), dp(this, 11));
        TextView left = text(this, label, 14, TEXT);
        r.addView(left, weight1());
        TextView right = text(this, value, 12, active ? ACCENT : TEXT2);
        right.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        right.setMaxWidth(dp(this, 220));
        r.addView(right);
        parent.addView(r, full());
    }

    private String controlStateText(BuddyNetworkDiagnostics.State state) {
        switch (state) {
            case ACTIVE: return getString(R.string.control_state_active);
            case CONFLICT: return getString(R.string.control_state_conflict);
            case ERROR: return getString(R.string.control_state_error);
            case STOPPED: return getString(R.string.control_state_stopped);
            default: return getString(R.string.control_state_off);
        }
    }

    private void openAccessibilityForControl() {
        Toast.makeText(this, R.string.control_service_missing, Toast.LENGTH_LONG).show();
        try {
            startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
        } catch (Exception e) {
            Toast.makeText(this, R.string.control_auto_need_accessibility, Toast.LENGTH_LONG).show();
        }
    }

    private void autoSetup() {
        if (!SetupState.accessibilityEnabled(this)) {
            new android.app.AlertDialog.Builder(this)
                    .setMessage(R.string.control_auto_need_accessibility)
                    .setPositiveButton(R.string.control_open_accessibility, (d, w) -> openAccessibilityForControl())
                    .setNegativeButton(android.R.string.cancel, null)
                    .show();
            return;
        }
        BuddyService service = BuddyService.get();
        if (service == null) {
            openAccessibilityForControl();
            return;
        }
        if (Linux.installed(this)) {
            service.startAll();
            if (OpenAiTunnel.configured(this)) OpenAiTunnel.start(this, null);
            renderControlSoon();
            return;
        }
        Toast.makeText(this, R.string.control_linux_installing, Toast.LENGTH_LONG).show();
        final Context app = getApplicationContext();
        new Thread(() -> {
            try {
                Linux.install(app);
                runOnUiThread(() -> {
                    BuddyService current = BuddyService.get();
                    if (current != null) current.startAll();
                    if (OpenAiTunnel.configured(app)) OpenAiTunnel.start(app, null);
                    Toast.makeText(this, R.string.control_linux_installed, Toast.LENGTH_LONG).show();
                    renderControlSoon();
                });
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(this,
                        getString(R.string.control_linux_failed, String.valueOf(e.getMessage())),
                        Toast.LENGTH_LONG).show());
            }
        }, "buddy-auto-setup").start();
    }

    private void startAll() {
        BuddyService service = BuddyService.get();
        if (service == null) {
            openAccessibilityForControl();
            return;
        }
        service.startAll();
        if (OpenAiTunnel.configured(this)) OpenAiTunnel.start(this, null);
        renderControlSoon();
        Toast.makeText(this, R.string.control_started, Toast.LENGTH_SHORT).show();
    }

    private void stopAll() {
        Prefs.setRemoteSession(this, false);
        Prefs.setCodexRemote(this, false);
        Background.setRestart(this, false);
        BuddyService service = BuddyService.get();
        if (service != null) {
            service.stopAll();
        } else {
            OpenAiTunnel.stop();
            ChatHub.get(this).stopAll();
            Background.stopHelper(this);
            MicServer.stop();
            OnPhone.stopLater();
            RemoteSession.stop();
            CodexRemote.stop();
            McpServer.revokeAllRuns();
        }
        renderControlSoon();
        Toast.makeText(this, R.string.control_stopped_done, Toast.LENGTH_LONG).show();
    }

    private void renderControlSoon() {
        new android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(() -> {
            if ("control".equals(page) && !isFinishing() && !isDestroyed()) render();
        }, 1200);
    }

    /**
     * Full, read-only diagnostic snapshot. It never starts/stops services, changes permissions, or
     * exposes tokens, keys, chat contents, screen contents, or notification contents.
     */
    private void showControlDiagnostics() {
        Toast.makeText(this, "Полная диагностика выполняется…", Toast.LENGTH_SHORT).show();
        final Context app = getApplicationContext();
        new Thread(() -> {
            final List<String[]> checks = new ArrayList<>();
            final String stamp = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date());
            final String created = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss Z", Locale.US).format(new Date());
            try {
                BuddyService service = BuddyService.get();
                String enabled = Settings.Secure.getString(app.getContentResolver(),
                        Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES);
                String component = new android.content.ComponentName(app, BuddyService.class).flattenToString();
                String shortComponent = new android.content.ComponentName(app, BuddyService.class).flattenToShortString();
                boolean a11yEnabled = enabled != null && (enabled.toLowerCase(Locale.ROOT)
                        .contains(component.toLowerCase(Locale.ROOT))
                        || enabled.toLowerCase(Locale.ROOT).contains(shortComponent.toLowerCase(Locale.ROOT)));
                LifecycleJournal.record(app, "diagnostic.accessibility_snapshot",
                        "enabledInSettings=" + a11yEnabled + "; serviceInstanceActive=" + (service != null));
                addDiagnostic(checks, "Accessibility: включение в Android", a11yEnabled ? "PASS" : "FAIL",
                        a11yEnabled ? "Компонент Buddy присутствует в enabled_accessibility_services."
                                : "Компонент Buddy отсутствует в enabled_accessibility_services.",
                        "Android Settings.Secure / BuddyService", "BuddyService.java; SetupState.java",
                        "Без включённой службы Buddy не получает события специальных возможностей.");
                addDiagnostic(checks, "Accessibility: подключённый экземпляр", service != null ? "PASS" : "FAIL",
                        service != null ? "BuddyService.get() вернул активный экземпляр."
                                : "BuddyService.get() вернул null; включённое разрешение не доказывает привязку службы.",
                        "Жизненный цикл AccessibilityService", "BuddyService.java; BuddyRuntime.java",
                        "Без активного экземпляра недоступны операции, зависящие от Accessibility.");

                boolean linuxInstalled = Linux.installed(app);
                LifecycleJournal.record(app, "diagnostic.linux_snapshot", "installed=" + linuxInstalled);
                addDiagnostic(checks, "Встроенная Linux-среда", linuxInstalled ? "PASS" : "FAIL",
                        linuxInstalled ? "Linux.installed() подтверждает наличие среды." : "Linux.installed() вернул false.",
                        "Проверка установки Linux", "Linux.java; Helper.java",
                        "Без среды Linux не запускаются встроенный терминал и Linux-инструменты.");
                if (linuxInstalled) {
                    long t0 = System.currentTimeMillis();
                    String output;
                    try {
                        output = Linux.exec(app, "uname -a; id", 12);
                        boolean commandOk = output != null && output.trim().endsWith("[exit 0]");
                        String safeOutput = output == null ? "Нет вывода." : output.trim();
                        if (safeOutput.length() > 900) safeOutput = safeOutput.substring(0, 900);
                        addDiagnostic(checks, "Linux: выполнение тестовой команды", commandOk ? "PASS" : "FAIL",
                                "Время: " + (System.currentTimeMillis() - t0) + " мс. Вывод: " + safeOutput,
                                "Linux.exec() / встроенная оболочка", "Linux.java; Shell.java; Helper.java",
                                "При отказе исследовать запуск процесса, оболочку и состояние Linux helper.");
                    } catch (Throwable e) {
                        addDiagnostic(checks, "Linux: выполнение тестовой команды", "FAIL",
                                diagnosticException(e), "Linux.exec() / встроенная оболочка",
                                "Linux.java; Shell.java; Helper.java",
                                "Сбой выполнения команды внутри встроенной Linux-среды.");
                    }
                } else {
                    addDiagnostic(checks, "Linux: выполнение тестовой команды", "SKIP",
                            "Тест пропущен: Linux-среда не установлена.", "Предварительное условие",
                            "Linux.java", "Сначала требуется восстановить установку Linux.");
                }

                boolean shizukuAvailable = ShizukuBridge.available();
                boolean shizukuPermission = ShizukuBridge.hasPermission();
                int shizukuUid = ShizukuBridge.serverUid();
                LifecycleJournal.record(app, "diagnostic.shizuku_snapshot",
                        "binderAvailable=" + shizukuAvailable + "; permission=" + shizukuPermission + "; uid=" + shizukuUid);
                addDiagnostic(checks, "Shizuku Binder и разрешение", shizukuAvailable && shizukuPermission
                                && (shizukuUid == 2000 || shizukuUid == 0) ? "PASS"
                                : shizukuAvailable ? "FAIL" : "WARN",
                        "available=" + shizukuAvailable + "; permission=" + shizukuPermission
                                + "; serverUid=" + shizukuUid
                                + (ShizukuBridge.lastError().isEmpty() ? "" : "; detail=" + ShizukuBridge.lastError()),
                        "Shizuku Binder / UserService", "ShizukuBridge.java; ShellUserService.java; Background.java",
                        "Для shell helper ожидается Shizuku UID 2000 (или root UID 0) и выданное Buddy разрешение.");

                boolean paired = Prefs.backgroundPaired(app);
                boolean helperAlive = paired && Background.alive(app);
                LifecycleJournal.record(app, "diagnostic.helper_snapshot",
                        "paired=" + paired + "; alive=" + helperAlive);
                addDiagnostic(checks, "Background helper", helperAlive ? "PASS" : paired ? "FAIL" : "WARN",
                        "Pairing=" + paired + "; Background.alive()=" + helperAlive,
                        "Background helper lifecycle", "Background.java; ShizukuBridge.java; Shell.java",
                        "При paired=true и alive=false исследовать запуск helper, Shizuku binding и watchdog.");

                boolean tokenPresent = Prefs.token(app) != null && !Prefs.token(app).trim().isEmpty();
                addDiagnostic(checks, "MCP token", tokenPresent ? "PASS" : "FAIL",
                        tokenPresent ? "Токен задан; значение намеренно не включено в отчёт."
                                : "Токен отсутствует или пуст.",
                        "Локальная конфигурация MCP", "Prefs.java; McpServer.java",
                        "Без токена авторизованные MCP-вызовы не смогут пройти проверку.");
                boolean mcpListening = service != null && service.mcpLocalListening();
                String mcpError = service == null ? "BuddyService недоступен." : service.mcpLocalError();
                String mcpHealth = probeMcpHealth(app);
                boolean mcpHealthy = mcpListening && "HTTP 200".equals(mcpHealth);
                LifecycleJournal.record(app, "diagnostic.mcp_snapshot",
                        "listener=" + mcpListening + "; authenticatedHealth=" + mcpHealthy);
                addDiagnostic(checks, "MCP localhost:8765 и /health", mcpHealthy ? "PASS" : "FAIL",
                        "mcpLocalListening=" + mcpListening + "; health=" + mcpHealth
                                + (mcpError == null || mcpError.trim().isEmpty() ? "" : "; listenerDetail=" + mcpError),
                        "MCP local listener и HTTP health endpoint", "BuddyService.java; McpServer.java",
                        "Разделяет отказ запуска listener и отказ HTTP health/auth; исследовать bind, маршрут /health и токен без вывода самого секрета.");

                boolean tunnelConfigured = OpenAiTunnel.configured(app);
                boolean tunnelRunning = OpenAiTunnel.running();
                String tunnelState = OpenAiTunnel.state(app);
                LifecycleJournal.record(app, "diagnostic.tunnel_snapshot",
                        "configured=" + tunnelConfigured + "; running=" + tunnelRunning);
                addDiagnostic(checks, "OpenAI Secure MCP Tunnel", tunnelRunning ? "PASS"
                                : tunnelConfigured ? "FAIL" : "WARN",
                        "configured=" + tunnelConfigured + "; running=" + tunnelRunning + "; state=" + tunnelState,
                        "OpenAiTunnel runtime", "OpenAiTunnel.java; BuddyRuntime.java",
                        "Если туннель настроен, но не запущен, исследовать старт клиента, авторизацию и сетевой маршрут. Секреты не выводятся.");

                for (BuddyNetworkDiagnostics.PortStatus p : BuddyNetworkDiagnostics.inspect(app)) {
                    String status;
                    switch (p.state) {
                        case ACTIVE: status = "PASS"; break;
                        case OFF: status = "WARN"; break;
                        case STOPPED: status = "WARN"; break;
                        default: status = "FAIL"; break;
                    }
                    String detail = p.detail == null || p.detail.isEmpty() ? "Состояние=" + p.state : p.detail;
                    addDiagnostic(checks, "Порт " + p.port + " (" + app.getString(p.label) + ")", status,
                            detail, "TCP listener / BuddyNetworkDiagnostics",
                            "BuddyNetworkDiagnostics.java; соответствующий сервис",
                            "При CONFLICT порт занят чужим процессом; Buddy не должен завершать его. При ERROR проверить владельца listener и журнал запуска.");
                }

                PowerManager pm = (PowerManager) app.getSystemService(Context.POWER_SERVICE);
                boolean batteryOk = pm != null && pm.isIgnoringBatteryOptimizations(app.getPackageName());
                addDiagnostic(checks, "Исключение из оптимизации батареи", batteryOk ? "PASS" : "WARN",
                        "isIgnoringBatteryOptimizations=" + batteryOk,
                        "Android PowerManager", "SetupState.java; Background.java",
                        "Без исключения MIUI/Android могут ограничивать длительную фоновую работу.");

                addDiagnostic(checks, "Чтение активного экрана", "WARN",
                        "Автоматический запуск сторонних приложений и чтение их экранов не выполнялись: требуется интерактивный тест на устройстве.",
                        "Accessibility window/frame retrieval", "Tools.java; BuddyService.java; Shell.java",
                        "Для проверки стороннего терминала и системных настроек нужно отдельно проверить получение окна, кадра и результат операции; этот отчёт не имитирует успешный тест.");
                addDiagnostic(checks, "Запуск приложения и возврат через Recents", "WARN",
                        "Не запускалось автоматически, чтобы диагностика не переключала пользователя между приложениями.",
                        "ActivityTaskManager / DisplayManager / hidden display lifecycle",
                        "Shell.java; Tools.java; Background.java",
                        "Известный симптом: карточка приложения возвращает на рабочий стол. Причина не установлена; проверить displayId, task affinity, жизненный цикл виртуального дисплея и возврат на основной дисплей.");
                addDiagnostic(checks, "Ввод текста и получение результата во внешнем приложении", "WARN",
                        "Не выполнялся автоматически; требуется отдельный тест с подтверждением пользователя.",
                        "Accessibility input dispatch / Shell input route",
                        "Tools.java; BuddyService.java; Shell.java",
                        "Известный симптом: внешнее приложение запускается, но ввод команды и возврат результата через Buddy не подтверждены.");

                android.app.ActivityManager am =
                        (android.app.ActivityManager) app.getSystemService(Context.ACTIVITY_SERVICE);
                android.app.ActivityManager.MemoryInfo mi = new android.app.ActivityManager.MemoryInfo();
                if (am != null) am.getMemoryInfo(mi);
                StringBuilder ownProcesses = new StringBuilder();
                if (am != null && am.getRunningAppProcesses() != null) {
                    for (android.app.ActivityManager.RunningAppProcessInfo proc : am.getRunningAppProcesses()) {
                        if (proc.processName != null && (proc.processName.equals(app.getPackageName())
                                || proc.processName.startsWith(app.getPackageName() + ":"))) {
                            if (ownProcesses.length() > 0) ownProcesses.append("; ");
                            ownProcesses.append(proc.processName).append(" pid=").append(proc.pid)
                                    .append(" importance=").append(proc.importance);
                        }
                    }
                }
                addDiagnostic(checks, "Процессы Buddy", ownProcesses.length() > 0 ? "INFO" : "WARN",
                        ownProcesses.length() > 0 ? ownProcesses.toString()
                                : "ActivityManager не вернул процессы Buddy (ограничение видимости Android возможно).",
                        "Android ActivityManager", "BuddyApp.java; BuddyService.java; BackgroundActivity.java",
                        "Отчёт показывает только собственные процессы приложения; Android не гарантирует видимость чужих процессов.");
                android.os.StatFs fs = new android.os.StatFs(app.getFilesDir().getPath());
                addDiagnostic(checks, "Ресурсы устройства", "INFO",
                        "RAM available=" + android.text.format.Formatter.formatShortFileSize(app, mi.availMem)
                                + "; lowMemory=" + mi.lowMemory
                                + "; app storage available=" + android.text.format.Formatter.formatShortFileSize(
                                app, fs.getAvailableBytes()),
                        "Android ActivityManager / StatFs", "Android system",
                        "Низкая память или нехватка места могут приводить к остановке фоновых процессов и сбоям установки.");

                final String report = buildDiagnosticText(app, created, checks);
                final String json = buildDiagnosticJson(app, created, checks);
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) return;
                    new android.app.AlertDialog.Builder(this)
                            .setTitle("Полная диагностика Buddy")
                            .setMessage(report)
                            .setPositiveButton("Сохранить TXT + JSON", (dialog, which) -> {
                                new Thread(() -> {
                                    try {
                                        saveDiagnosticFile(app, "Buddy-diagnostics-" + stamp + ".txt",
                                                "text/plain", report);
                                        saveDiagnosticFile(app, "Buddy-diagnostics-" + stamp + ".json",
                                                "application/json", json);
                                        runOnUiThread(() -> Toast.makeText(this,
                                                "Отчёты сохранены в Download/Buddy/", Toast.LENGTH_LONG).show());
                                    } catch (Exception e) {
                                        runOnUiThread(() -> new android.app.AlertDialog.Builder(this)
                                                .setTitle("Не удалось сохранить отчёт")
                                                .setMessage(diagnosticException(e))
                                                .setPositiveButton(android.R.string.ok, null).show());
                                    }
                                }, "buddy-diagnostics-save").start();
                            })
                            .setNegativeButton(android.R.string.ok, null)
                            .show();
                });
            } catch (Throwable e) {
                final String failure = diagnosticException(e);
                runOnUiThread(() -> new android.app.AlertDialog.Builder(this)
                        .setTitle("Ошибка полной диагностики")
                        .setMessage(failure)
                        .setPositiveButton(android.R.string.ok, null).show());
            }
        }, "buddy-full-diagnostics").start();
    }

    private static String probeMcpHealth(Context c) {
        HttpURLConnection connection = null;
        try {
            String token = Prefs.token(c);
            if (token == null || token.trim().isEmpty()) return "SKIPPED: MCP token missing";
            connection = (HttpURLConnection) new URL("http://127.0.0.1:8765/health").openConnection();
            connection.setConnectTimeout(2500);
            connection.setReadTimeout(2500);
            connection.setRequestMethod("GET");
            connection.setRequestProperty("Authorization", "Bearer " + token);
            return "HTTP " + connection.getResponseCode();
        } catch (Exception e) {
            return diagnosticException(e);
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static void addDiagnostic(List<String[]> rows, String name, String status, String evidence,
                                      String component, String files, String impact) {
        rows.add(new String[]{name, status, evidence, component, files, impact});
    }

    private static String diagnosticException(Throwable error) {
        StringBuilder b = new StringBuilder(error.getClass().getName());
        if (error.getMessage() != null) b.append(": ").append(error.getMessage());
        java.io.StringWriter sw = new java.io.StringWriter();
        error.printStackTrace(new java.io.PrintWriter(sw));
        String trace = sw.toString();
        if (trace.length() > 2200) trace = trace.substring(0, 2200);
        return b.append("\n").append(trace).toString();
    }

    private static String buildDiagnosticText(Context c, String created, List<String[]> rows) {
        StringBuilder b = new StringBuilder();
        b.append("BUDDY FULL DIAGNOSTIC REPORT\nCreated: ").append(created)
                .append("\nVersion: ").append(BuildInfo.VERSION).append(" (code ").append(BuildInfo.VERSION_CODE).append(")")
                .append("\nPackage: ").append(c.getPackageName())
                .append("\nDevice: ").append(Build.MANUFACTURER).append(" ").append(Build.MODEL)
                .append("\nAndroid: ").append(Build.VERSION.RELEASE).append(" / API ").append(Build.VERSION.SDK_INT)
                .append("\nABI: ").append(Build.SUPPORTED_ABIS.length == 0 ? "unknown" : Build.SUPPORTED_ABIS[0])
                .append("\n\nSTATUS: PASS=confirmed, FAIL=check failed, WARN=off/not configured, INFO=information.\n");
        int failures = 0;
        for (String[] r : rows) if ("FAIL".equals(r[1])) failures++;
        b.append("Confirmed failures: ").append(failures).append("\n");
        for (String[] r : rows) {
            b.append("\n[").append(r[1]).append("] ").append(r[0])
                    .append("\nEvidence: ").append(r[2])
                    .append("\nComponent: ").append(r[3])
                    .append("\nSource areas to inspect: ").append(r[4])
                    .append("\nImpact / next investigation: ").append(r[5]).append("\n");
        }
        b.append("\nLIFECYCLE HISTORY (timestamps are epoch milliseconds; entries are ordered oldest to newest):\n")
                .append(LifecycleJournal.recent(c));
        b.append("\nCause attribution: directly recorded events are confirmed observations. On Android 10/API 29, Android does not expose ApplicationExitInfo; if no explicit stop event exists, the process exit cause remains UNKNOWN. No root cause is inferred from a snapshot alone.\n");
        b.append("\nPrivacy: MCP tokens, runtime API keys, chat messages, screen contents and notification contents are excluded.\n")
                .append("Diagnostic findings identify evidence and investigation areas; they do not claim an unproven root cause.\n");
        return b.toString();
    }

    private static String buildDiagnosticJson(Context c, String created, List<String[]> rows) {
        StringBuilder b = new StringBuilder("{\n  \"schema\": \"buddy-diagnostics-v1\",\n");
        b.append("  \"created\": \"").append(jsonEscape(created)).append("\",\n")
                .append("  \"version\": \"").append(jsonEscape(BuildInfo.VERSION)).append("\",\n")
                .append("  \"versionCode\": ").append(BuildInfo.VERSION_CODE).append(",\n")
                .append("  \"package\": \"").append(jsonEscape(c.getPackageName())).append("\",\n")
                .append("  \"device\": \"").append(jsonEscape(Build.MANUFACTURER + " " + Build.MODEL)).append("\",\n")
                .append("  \"android\": \"").append(jsonEscape(Build.VERSION.RELEASE)).append("\",\n")
                .append("  \"api\": ").append(Build.VERSION.SDK_INT).append(",\n")
                .append("  \"lifecycleHistory\": \"").append(jsonEscape(LifecycleJournal.recent(c))).append("\",\n")
                .append("  \"checks\": [\n");
        for (int i = 0; i < rows.size(); i++) {
            String[] r = rows.get(i);
            if (i > 0) b.append(",\n");
            b.append("    {\"name\":\"").append(jsonEscape(r[0])).append("\",")
                    .append("\"status\":\"").append(jsonEscape(r[1])).append("\",")
                    .append("\"evidence\":\"").append(jsonEscape(r[2])).append("\",")
                    .append("\"component\":\"").append(jsonEscape(r[3])).append("\",")
                    .append("\"sourceAreas\":\"").append(jsonEscape(r[4])).append("\",")
                    .append("\"impact\":\"").append(jsonEscape(r[5])).append("\"}");
        }
        return b.append("\n  ]\n}\n").toString();
    }

    private static String jsonEscape(String value) {
        if (value == null) return "";
        StringBuilder b = new StringBuilder();
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            switch (ch) {
                case '\\': b.append("\\\\"); break;
                case '"': b.append("\\\""); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default: if (ch >= 0x20) b.append(ch);
            }
        }
        return b.toString();
    }

    /** Android 10+ scoped-storage export; files are created only in Download/Buddy. */
    private static void saveDiagnosticFile(Context c, String name, String mime, String content) throws Exception {
        ContentValues values = new ContentValues();
        values.put(MediaStore.MediaColumns.DISPLAY_NAME, name);
        values.put(MediaStore.MediaColumns.MIME_TYPE, mime);
        values.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Buddy");
        values.put(MediaStore.MediaColumns.IS_PENDING, 1);
        Uri uri = c.getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
        if (uri == null) throw new java.io.IOException("MediaStore did not create a Download item.");
        boolean complete = false;
        try (OutputStream out = c.getContentResolver().openOutputStream(uri)) {
            if (out == null) throw new java.io.IOException("Could not open report output stream.");
            out.write(content.getBytes(StandardCharsets.UTF_8));
            out.flush();
            complete = true;
        } finally {
            if (complete) {
                ContentValues ready = new ContentValues();
                ready.put(MediaStore.MediaColumns.IS_PENDING, 0);
                c.getContentResolver().update(uri, ready, null, null);
            } else {
                c.getContentResolver().delete(uri, null, null);
            }
        }
    }

    private void appearanceSection() {
        LinearLayout ap = card();
        ap.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 16));
        ap.addView(fieldLabel(getString(R.string.setup_theme_mode), null));
        ap.addView(segmented(this, Theme.modes(this), Prefs.themeMode(this), false, v -> {
            Prefs.setThemeMode(this, v);
            themeChanged();
        }), topGap(8));
        ap.addView(fieldLabel(getString(R.string.setup_accent), Theme.hex(Prefs.accent(this))), topGap(18));
        ap.addView(swatches(), topGap(10));
        ap.addView(fieldLabel(getString(R.string.setup_surface), null), topGap(18));
        ap.addView(segmented(this, Theme.surfaces(this), Prefs.surface(this), false, v -> {
            Prefs.setSurface(this, v);
            themeChanged();
        }), topGap(8));
        TextView sn = text(this, getString(R.string.setup_surface_note), 13, MUTED);
        ap.addView(sn, topGap(8));
        // Buddy's look: the drawn face, or a picture the user picks (issue #10)
        boolean own = Face.picture(this) != null;
        ap.addView(fieldLabel(getString(R.string.setup_face), null), topGap(18));
        LinearLayout fr = row(this);
        fr.setGravity(Gravity.CENTER_VERTICAL);
        FrameLayout ft = new FrameLayout(this);
        ft.setBackground(oval(ACCENT_SOFT));
        ImageView fv = new ImageView(this);
        Face.set(fv, R.drawable.bubble_face);
        int fs = dp(this, Face.size(this, 30, 36));
        ft.addView(fv, new FrameLayout.LayoutParams(fs, fs, Gravity.CENTER));
        fr.addView(ft, new LinearLayout.LayoutParams(dp(this, 38), dp(this, 38)));
        LinearLayout.LayoutParams fp = weight1();
        fp.setMarginStart(dp(this, 12));
        fr.addView(segmented(this, new String[][]{{"buddy", getString(R.string.setup_face_buddy)},
                {"picture", getString(R.string.setup_face_picture)}}, own ? "picture" : "buddy", false, v -> {
            Prefs.setFace(this, v);
            if ("picture".equals(v) && Face.picture(this) == null) { // none saved yet, or it can't be read
                Prefs.setFace(this, "buddy");
                pickFace();
            } else {
                faceChanged();
            }
        }), fp);
        ap.addView(fr, topGap(10));
        ap.addView(text(this, getString(R.string.setup_face_note) + " " + getString(R.string.setup_face_gif), 13, MUTED),
                topGap(8));
        if (own) {
            TextView change = text(this, getString(R.string.setup_face_change), 14, ACCENT_TEXT);
            change.setPaddingRelative(0, dp(this, 4), 0, dp(this, 4));
            change.setOnClickListener(v -> pickFace());
            ap.addView(change, topGap(6));
        }
        if (own && Face.animated(this)) { // how an animated picture plays on the bubble (issue #68)
            ap.addView(fieldLabel(getString(R.string.setup_face_anim), null), topGap(14));
            ap.addView(segmented(this, new String[][]{{"loop", getString(R.string.setup_face_anim_loop)},
                    {"once", getString(R.string.setup_face_anim_once)}, {"off", getString(R.string.setup_face_anim_off)}},
                    Prefs.faceAnim(this), false, v -> {
                        Prefs.setFaceAnim(this, v);
                        faceChanged();
                    }), topGap(8));
            ap.addView(text(this, getString(R.string.setup_face_anim_note), 13, MUTED), topGap(8));
        }
        addCard(ap);

    }

    /**
     * Agents and models: what new chats use (the default agent and its model) and what safety checks run on, then
     * everything that's connected (plans, services, models on this phone) with its state and what it costs,
     * Add a connection, the agents installed, GitHub and the download server. Each row opens the screen that already
     * sets that thing up.
     */
    private void agentSection() {
        TextView lead = text(this, getString(R.string.agents_lead), 15, TEXT2);
        lead.setPaddingRelative(dp(this, 20), 0, dp(this, 20), 0);
        list.addView(lead, full());

        // ---- new chats use
        String backend = Prefs.backend(this);
        list.addView(sectionLabel(this, getString(R.string.agents_new_chats)));
        LinearLayout nc = card();
        nc.setPaddingRelative(dp(this, 16), dp(this, 16), dp(this, 16), dp(this, 14));
        LinearLayout top = row(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.addView(agentTile(this, backend));
        LinearLayout tt = column(this);
        tt.setPaddingRelative(dp(this, 12), 0, dp(this, 8), 0);
        tt.addView(title(this, Account.nameOf(backend), 17));
        String d = Models.agentDefault(backend);
        tt.addView(single(text(this, d.isEmpty() ? getString(R.string.agents_model_default) : Models.label(backend, d), 14, TEXT2)));
        boolean ready = SetupState.signedIn(this, backend);
        String on = ready ? runsOn(backend, d) : getString(R.string.agents_not_set_up);
        if (!on.isEmpty()) tt.addView(single(text(this, on, 13, ready ? MUTED : ERR)));
        top.addView(tt, weight1());
        top.addView(pill(getString(R.string.agents_change), v -> pickAgentSheet()));
        nc.addView(top, full());
        View line = divider();
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(this, 1));
        lp.topMargin = dp(this, 14);
        nc.addView(line, lp);
        nc.addView(protect(smallJobsRow()), full()); // what checks the agents' taps: the user's own choice
        addCard(nc);

        // ---- connected
        list.addView(sectionLabel(this, getString(R.string.agents_connected)));
        LinearLayout g = card();
        for (Object[] c : connected()) {
            if (g.getChildCount() > 0) g.addView(divider(), lineParams());
            g.addView(connectionRow((View) c[0], (String) c[1], (String) c[2], (String) c[3], (Integer) c[4], (String) c[5],
                    (View.OnClickListener) c[6]), full());
        }
        if (g.getChildCount() == 0) {
            TextView none = text(this, getString(R.string.agents_none_connected), 15, MUTED);
            none.setPaddingRelative(dp(this, 16), dp(this, 16), dp(this, 16), dp(this, 16));
            g.addView(none, full());
        }
        addCard(g);
        for (Providers.P p : Providers.all()) { // the check's warning: it answered, but can't use the phone
            if (p.off || OnPhone.ID.equals(p.id) || !Connections.noTools(this, p.id)) continue;
            LinearLayout w = card();
            w.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 4));
            LinearLayout wr = row(this);
            wr.setGravity(Gravity.TOP);
            wr.addView(icon(this, R.drawable.ms_warning, ERR, 20));
            LinearLayout wt = column(this);
            wt.setPaddingRelative(dp(this, 12), 0, 0, 0);
            wt.addView(text(this, getString(R.string.conn_no_tools_warning, p.name), 14, TEXT2));
            TextView see = text(this, getString(R.string.agents_see_what), 14, ACCENT_TEXT);
            see.setTypeface(sans(this, 600));
            see.setMinHeight(dp(this, 44));
            see.setGravity(Gravity.CENTER_VERTICAL);
            see.setOnClickListener(v -> startActivity(new Intent(this, ConnectionActivity.class).putExtra("id", p.id)));
            wt.addView(see, wrap());
            wr.addView(wt, weight1());
            w.addView(wr, full());
            LinearLayout.LayoutParams wp = full();
            wp.setMargins(dp(this, 16), dp(this, 10), dp(this, 16), 0);
            list.addView(w, wp);
        }
        Button add = button(this, getString(R.string.agents_add), true);
        add.setCompoundDrawablesRelativeWithIntrinsicBounds(tinted(R.drawable.ms_add, ON_ACCENT), null, null, null);
        add.setOnClickListener(v -> startActivity(new Intent(this, AddConnectionActivity.class)));
        LinearLayout.LayoutParams ap = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(this, 54));
        ap.setMargins(dp(this, 16), dp(this, 16), dp(this, 16), 0);
        list.addView(add, ap);

        // ---- agents installed
        list.addView(sectionLabel(this, getString(R.string.agents_installed)));
        LinearLayout ai = card();
        ai.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 14));
        Ui.Flow chips = new Ui.Flow(this, 8);
        for (Account a : Account.ALL) chips.addView(agentChip(a));
        ai.addView(chips, full());
        TextView why = text(this, getString(R.string.agents_installed_info), 13, MUTED);
        ai.addView(why, topGap(12));
        addCard(ai);

        // ---- more
        list.addView(sectionLabel(this, getString(R.string.agents_more)));
        LinearLayout more = card();
        boolean gh = GitHub.login != null && !GitHub.login.isEmpty();
        more.addView(valueRow("GitHub", gh ? "@" + GitHub.login : getString(R.string.agents_github_none),
                v -> startActivity(new Intent(this, GitHubActivity.class))), full());
        more.addView(divider(), lineParams());
        // what a chat on Default uses, per agent (issue #20)
        int set = 0;
        for (Account one : Account.ALL) if (!Models.agentDefault(one.agent).isEmpty()) set++;
        more.addView(valueRow(getString(R.string.api_keys_defaults), set == 0 ? getString(R.string.api_keys_own_default)
                : getResources().getQuantityString(R.plurals.agents_defaults_set, set, set), v -> defaultsSheet(this)), full());
        more.addView(divider(), lineParams());
        // where Buddy's Linux downloads from: Alpine's and npm's own servers, a mirror in the country, or the user's own
        more.addView(valueRow(getString(R.string.setup_mirror), mirrorLabel(Mirrors.current(this)), v -> mirrorSheet()), full());
        addCard(more);
    }

    /** "On your Claude plan": what the default agent's chats run on, "" when its model line says it already. */
    private String runsOn(String agent, String model) {
        if (Providers.of(model) != null) return ""; // "… via OpenRouter"
        Account a = Account.of(agent);
        switch (agent) {
            case "claude": return SetupState.ownModels(this, agent) ? getString(R.string.agents_on_claude) : "";
            case "codex": return SetupState.planSignedIn(this, agent) ? getString(R.string.agents_on_chatgpt) : "";
            case "agy": return getString(R.string.agents_on_google);
            case "grok": return getString(R.string.agents_on_grok);
            case "copilot": return getString(R.string.agents_on_copilot);
            default: return a.plan.isEmpty() ? "" : getString(R.string.agents_on, a.planLabel()); // OpenCode, Pi
        }
    }

    /** "Small jobs use Haiku": the model the smart reviewer runs on, for chats of the default agent (Reviewer.harness). */
    private View smallJobsRow() {
        String h = Reviewer.harness(this, Prefs.backend(this));
        LinearLayout r = row(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPaddingRelative(0, dp(this, 12), 0, 0);
        LinearLayout t = column(this);
        t.setPaddingRelative(0, 0, dp(this, 8), 0);
        r.addView(t, weight1());
        if (h == null) { // neither Claude Code nor Codex: nothing to run the checks on
            t.addView(title(this, getString(R.string.agents_small_none), 15));
            t.addView(text(this, getString(R.string.agents_small_none_info), 13, MUTED));
            return r;
        }
        String m = Prefs.reviewerModel(this, h);
        // Claude Code without its plan runs on a service, and Buddy maps every model it names, Haiku too, to that
        // service's model (Providers.claudeEnv): that's the one it really uses, and picking another changes nothing
        Providers.P svc = null;
        if ("claude".equals(h) && !SetupState.ownModels(this, h)) {
            svc = Providers.of(Models.agentDefault("claude"));
            if (svc == null && !Providers.forAgent("claude").isEmpty()) svc = Providers.forAgent("claude").get(0);
        }
        String shown = svc != null ? Models.label(h, Providers.ref(svc, svc.defaultModel()))
                : !m.isEmpty() ? Models.label(h, m) : "claude".equals(h) ? "Haiku" : getString(R.string.agents_small_codex);
        t.addView(title(this, getString(R.string.agents_small, shown), 15));
        t.addView(text(this, getString(m.isEmpty() && svc == null ? R.string.agents_small_info_cheap : R.string.agents_small_info,
                Account.nameOf(h)), 13, MUTED));
        if (svc == null) {
            r.addView(pill(getString(R.string.agents_change), v -> modelSheet(this, h, m, getString("claude".equals(h)
                    ? R.string.reviewer_default_claude : R.string.reviewer_default_codex), false, picked -> {
                Prefs.setReviewerModel(this, h, picked);
                render();
            })));
        }
        return r;
    }

    /** The default agent: the ones ready to answer, then the others, which lead to their setup. Then its model. */
    private void pickAgentSheet() {
        LinearLayout c = column(this);
        TextView h = title(this, getString(R.string.agents_pick_title), 18);
        h.setPaddingRelative(0, 0, 0, dp(this, 8));
        c.addView(h);
        final Dialog[] d = new Dialog[1];
        java.util.Set<String> off = notReady();
        for (int pass = 0; pass < 2; pass++) {
            for (Account a : Account.ALL) {
                boolean ready = !off.contains(a.agent);
                if (ready != (pass == 0)) continue;
                LinearLayout r = row(this);
                r.setGravity(Gravity.CENTER_VERTICAL);
                r.setPaddingRelative(dp(this, 4), dp(this, 10), dp(this, 4), dp(this, 10));
                r.setBackgroundResource(ripple(this, false));
                r.addView(agentTile(this, a.agent));
                LinearLayout t = column(this);
                t.setPaddingRelative(dp(this, 14), 0, 0, 0);
                LinearLayout nm = row(this);
                nm.setGravity(Gravity.CENTER_VERTICAL);
                nm.addView(title(this, a.name(), 15));
                if (a.freeTier()) {
                    LinearLayout.LayoutParams fp = wrap();
                    fp.setMarginStart(dp(this, 8));
                    nm.addView(freeTag(this), fp);
                }
                t.addView(nm);
                t.addView(text(this, ready ? a.tagline() : getString(R.string.agents_pick_set_up), 13, MUTED));
                r.addView(t, weight1());
                if (a.agent.equals(Prefs.backend(this))) r.addView(icon(this, R.drawable.ms_check, ACCENT, 22));
                if (!ready) r.setAlpha(0.6f);
                r.setOnClickListener(v -> {
                    d[0].dismiss();
                    if (!ready) {
                        openAgent(a.agent);
                        return;
                    }
                    Prefs.setBackend(this, a.agent);
                    render();
                    pickDefault(this, a.agent, this::render); // then its model (closed: it keeps the one it has)
                });
                c.addView(r, full());
            }
        }
        d[0] = bottomSheet(this, c);
        d[0].show();
    }

    /**
     * Everything that's set up and usable, as rows {tile, name, runs in, status, status color, cost, on tap}: the
     * agents' own sign-ins, the services, the models on this phone. A cost Buddy can't know (a provider
     * connected inside OpenCode or Pi) is left blank rather than guessed.
     */
    private List<Object[]> connected() {
        List<Object[]> out = new ArrayList<>();
        String signedIn = getString(R.string.conn_status_signed_in), freeOrPlan = getString(R.string.agents_cost_free_or_plan);
        if (SetupState.ownModels(this, "claude")) out.add(plan("claude", getString(R.string.agents_claude_plan), signedIn,
                getString(R.string.agents_cost_subscription)));
        if (SetupState.planSignedIn(this, "codex")) out.add(plan("codex", getString(R.string.agents_chatgpt_plan), signedIn,
                getString(R.string.agents_cost_subscription)));
        if (SetupState.signedIn(this, "opencode")) {
            out.add(plan("opencode", getString(R.string.conn_opencode_free), getString(R.string.conn_status_ready),
                    getString(R.string.agents_cost_free)));
            String p = Account.OPENCODE.plan; // providers connected in OpenCode itself: a plan or a key, Buddy can't tell
            if (!p.isEmpty() && !"free models".equals(p)) out.add(plan("opencode", p, signedIn, ""));
        }
        // (these three have free use within limits and paid plans; which one the account has, they don't say)
        if (SetupState.signedIn(this, "agy")) out.add(plan("agy", getString(R.string.agents_google), signedIn, freeOrPlan));
        if (SetupState.signedIn(this, "grok")) out.add(plan("grok", getString(R.string.agents_grok), signedIn, freeOrPlan));
        if (SetupState.signedIn(this, "copilot")) out.add(plan("copilot", getString(R.string.agents_copilot), signedIn, freeOrPlan));
        if (SetupState.ownModels(this, "pi")) { // (not when Pi is there for Buddy's services alone: their rows say so)
            // one row per provider Pi is signed in to: a plan when it's an account's sign-in, else a key
            String types = Account.PI.piTypes;
            if (types.isEmpty()) out.add(plan("pi", Account.PI.planLabel(), signedIn, ""));
            else for (String t : types.split(",")) {
                String id = t.trim().replaceFirst(":.*", "");
                if (id.isEmpty()) continue;
                boolean account = Account.PI.piPlan(id);
                String name = !account ? Account.piName(id) : "anthropic".equals(id) ? getString(R.string.agents_claude_plan)
                        : "openai-codex".equals(id) ? getString(R.string.agents_chatgpt_plan)
                        : "github-copilot".equals(id) ? getString(R.string.agents_copilot) : Account.piName(id);
                out.add(plan("pi", name, account ? signedIn : getString(R.string.conn_status_key), !account
                        ? getString(R.string.agents_cost_pay) : "github-copilot".equals(id) ? freeOrPlan
                        : getString(R.string.agents_cost_subscription)));
            }
        }
        for (Providers.P p : Providers.all()) {
            if (OnPhone.ID.equals(p.id)) continue; // (below, by model)
            // every service the same way, a key online or a server of your own: who runs it, its state (or what's
            // left, where it says), what it costs
            Connections.refreshBalance(this, p, false);
            String runs = Connections.runs(this, p);
            String[] st = ConnectionActivity.status(this, p);
            String bal = Connections.balance(p.id);
            if ("ok".equals(st[1]) && bal != null && !bal.isEmpty()) st = new String[]{bal, "text"};
            int color = "ok".equals(st[1]) ? OK : "err".equals(st[1]) ? ERR : "text".equals(st[1]) ? TEXT : MUTED;
            out.add(new Object[]{letterTile(p.name), p.name, runs, st[0], color, Connections.cost(this, p),
                    (View.OnClickListener) v -> startActivity(new Intent(this, ConnectionActivity.class).putExtra("id", p.id))});
        }
        // the models on this phone, in one row (they share a screen and an engine): by name when there's one,
        // else their names on the second line
        boolean engine = OnPhone.engineReady(this);
        List<String> onPhone = new ArrayList<>();
        for (OnPhone.Model m : OnPhone.downloaded(this)) onPhone.add(m.name);
        if (!onPhone.isEmpty()) {
            String lite = getString(R.string.agents_runs_in_lite, Account.nameOf("opencode"));
            out.add(new Object[]{iconTile(this, R.drawable.ms_memory), onPhone.size() == 1 ? getString(R.string.agents_on_phone, onPhone.get(0))
                    : getString(R.string.onphone_title),
                    onPhone.size() == 1 ? lite : android.text.TextUtils.join(", ", onPhone) + "\n" + lite,
                    getString(engine ? R.string.conn_status_ready : R.string.agents_engine_missing), engine ? OK : MUTED,
                    getString(R.string.agents_cost_offline),
                    (View.OnClickListener) v -> startActivity(new Intent(this, OnPhoneActivity.class))});
        }
        return out;
    }

    private Object[] plan(String agent, String name, String status, String cost) {
        return new Object[]{agentTile(this, agent), name, getString(R.string.agents_runs_in, Account.nameOf(agent)), status, OK,
                cost, (View.OnClickListener) v -> openAgent(agent)};
    }

    private View connectionRow(View tile, String name, String runs, String status, int color, String cost, View.OnClickListener l) {
        LinearLayout r = row(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 14));
        r.setBackgroundResource(ripple(this, false));
        r.addView(tile);
        LinearLayout t = column(this);
        t.setPaddingRelative(dp(this, 12), 0, dp(this, 8), 0);
        t.addView(single(title(this, name, 16)));
        t.addView(runs.contains("\n") ? text(this, runs, 13, MUTED) : single(text(this, runs, 13, MUTED))); // (names, then the agent)
        r.addView(t, weight1());
        LinearLayout s = column(this);
        s.setGravity(Gravity.END);
        TextView st = text(this, status, 13, color);
        st.setTypeface(sans(this, 600));
        s.addView(st, wrap());
        if (!cost.isEmpty()) s.addView(text(this, cost, 12, MUTED), wrap());
        r.addView(s, wrap());
        r.setOnClickListener(l);
        return r;
    }

    /** A service's tile: its first letter. */
    private View letterTile(String name) {
        TextView t = text(this, name.isEmpty() ? "?" : name.substring(0, 1).toUpperCase(locale(this)), 16, TEXT);
        t.setTypeface(sans(this, 700));
        t.setGravity(Gravity.CENTER);
        t.setBackground(rounded(this, CARD2, 11));
        t.setLayoutParams(new LinearLayout.LayoutParams(dp(this, 40), dp(this, 40)));
        return t;
    }

    /** An agent with its version, or "not installed" (dashed); tap to install, sign in or update. */
    private View agentChip(Account a) {
        boolean has = SetupState.installed(this, a.agent);
        String label = has ? a.name() : getString(R.string.agents_not_installed, a.name());
        TextView t = text(this, label, 13, has ? TEXT : MUTED);
        t.setTypeface(sans(this, 500));
        if (has && !a.version.isEmpty()) {
            android.text.SpannableStringBuilder b = new android.text.SpannableStringBuilder(label + " ");
            int from = b.length();
            b.append(a.version);
            b.setSpan(new android.text.style.ForegroundColorSpan(MUTED), from, b.length(), 0);
            b.setSpan(new android.text.style.TypefaceSpan(mono(this, 400)), from, b.length(), 0);
            t.setText(b);
        }
        t.setPaddingRelative(dp(this, 11), dp(this, 7), dp(this, 11), dp(this, 7));
        android.graphics.drawable.GradientDrawable bg = rounded(this, has ? CARD2 : 0x00000000, 12);
        if (!has) bg.setStroke(dp(this, 1), MUTED, dp(this, 4), dp(this, 3));
        t.setBackground(bg);
        t.setOnClickListener(v -> openAgent(a.agent));
        return t;
    }

    /** "Change": a small rounded button. */
    private View pill(String label, View.OnClickListener l) {
        Button b = button(this, label, false);
        b.setBackground(rounded(this, CARD2, 22));
        b.setOnClickListener(l);
        return b;
    }

    private LinearLayout valueRow(String title, String value, View.OnClickListener l) {
        LinearLayout r = row(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPaddingRelative(dp(this, 16), dp(this, 8), dp(this, 16), dp(this, 8));
        r.setMinimumHeight(dp(this, 56));
        r.setBackgroundResource(ripple(this, false));
        r.addView(text(this, title, 16, TEXT), weight1());
        TextView v = single(text(this, value, 14, MUTED));
        v.setMaxWidth(dp(this, 200));
        r.addView(v, wrap());
        r.setOnClickListener(l);
        return r;
    }

    private android.graphics.drawable.Drawable tinted(int res, int color) {
        android.graphics.drawable.Drawable dr = getDrawable(res).mutate();
        dr.setTint(color);
        dr.setBounds(0, 0, dp(this, 18), dp(this, 18));
        return dr;
    }

    /** The MCP phone tools are managed inside Buddy; no external terminal setup is needed. */
    private void phoneToolsSection() {
        list.addView(sectionLabel(this, getString(R.string.setup_phone_tools)));
        LinearLayout mcp = card();
        mcp.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 16));
        mcp.addView(text(this, getString(R.string.setup_phone_tools_info), 14, MUTED));
        BuddyService service = BuddyService.get();
        boolean ready = service != null && service.mcpLocalListening();
        String status = ready ? getString(R.string.control_state_active)
                : getString(R.string.control_state_stopped);
        mcp.addView(text(this, getString(R.string.control_port_value, McpServer.PORT, status), 13,
                ready ? ACCENT : MUTED), topGap(10));
        Button control = button(this, getString(R.string.settings_control), false);
        control.setOnClickListener(v -> {
            page = "control";
            render();
        });
        mcp.addView(control, topGap(12));
        addCard(mcp);
    }

    /** Remote Control sessions for Claude and Codex, plus cleanup of orphaned local chat records. */
    private void remoteSection() {
        list.addView(sectionLabel(this, getString(R.string.setup_remote_control)));
        LinearLayout rcc = card();
        boolean claudeIn = SetupState.planSignedIn(this, "claude");
        rcc.addView(switchRow(this, getString(R.string.setup_remote_session), getString(R.string.setup_remote_session_info),
                Prefs.remoteSession(this), on -> {
            if (on && !claudeIn) {
                Toast.makeText(this, R.string.setup_remote_sign_in_first, Toast.LENGTH_LONG).show();
                render();
                return;
            }
            Prefs.setRemoteSession(this, on);
            if (on) RemoteSession.ensure(this);
            else RemoteSession.stop();
            render();
        }), full());
        if (Prefs.remoteSession(this)) {
            LinearLayout st = row(this);
            st.setPaddingRelative(dp(this, 16), 0, dp(this, 16), dp(this, 14));
            RemoteSession.State rs = RemoteSession.state;
            st.addView(dot(this, rs == RemoteSession.State.ACTIVE ? OK : rs == RemoteSession.State.ERROR ? ERR : ACCENT, 8));
            TextView stt = monoText(this, rs == RemoteSession.State.ACTIVE
                    ? getString(R.string.setup_remote_active, Prefs.remoteName(this))
                    : rs == RemoteSession.State.ERROR ? RemoteSession.detail
                    : getString(rs == RemoteSession.State.STARTING ? R.string.setup_remote_starting
                    : R.string.setup_remote_stopped), 12,
                    rs == RemoteSession.State.ERROR ? ERR : MUTED);
            stt.setPaddingRelative(dp(this, 8), 0, 0, 0);
            st.addView(stt, weight1());
            rcc.addView(st, full());
            if (rs == RemoteSession.State.ACTIVE && RemoteSession.url != null) {
                Button open = button(this, getString(R.string.setup_remote_open), false);
                open.setOnClickListener(v -> {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(RemoteSession.url)));
                    } catch (Exception e) {
                        Toast.makeText(this, R.string.setup_remote_open_failed, Toast.LENGTH_SHORT).show();
                    }
                });
                LinearLayout.LayoutParams op = wrap();
                op.setMargins(dp(this, 16), 0, dp(this, 16), dp(this, 14));
                rcc.addView(open, op);
            }
        }
        // a Codex session for the ChatGPT app (CodexRemote)
        rcc.addView(divider(), lineParams());
        boolean codexIn = SetupState.planSignedIn(this, "codex");
        rcc.addView(switchRow(this, getString(R.string.setup_codex_session), getString(R.string.setup_codex_session_info),
                Prefs.codexRemote(this), on -> {
            if (on && !codexIn) {
                Toast.makeText(this, getString(R.string.setup_set_up_first, "Codex"), Toast.LENGTH_LONG).show();
                render();
                return;
            }
            Prefs.setCodexRemote(this, on);
            if (on) CodexRemote.ensure(this);
            else CodexRemote.stop();
            render();
        }), full());
        if (Prefs.codexRemote(this)) {
            LinearLayout cs = row(this);
            cs.setPaddingRelative(dp(this, 16), 0, dp(this, 16), dp(this, 14));
            CodexRemote.State cr = CodexRemote.state;
            cs.addView(dot(this, cr == CodexRemote.State.ACTIVE ? OK : cr == CodexRemote.State.ERROR ? ERR : ACCENT, 8));
            TextView cst = monoText(this, cr == CodexRemote.State.ACTIVE ? getString(R.string.setup_codex_active)
                    : cr == CodexRemote.State.ERROR ? CodexRemote.detail
                    : getString(cr == CodexRemote.State.STARTING ? R.string.setup_remote_starting : R.string.setup_remote_stopped),
                    12, cr == CodexRemote.State.ERROR ? ERR : MUTED);
            cst.setPaddingRelative(dp(this, 8), 0, 0, 0);
            cs.addView(cst, weight1());
            rcc.addView(cs, full());
            if (cr == CodexRemote.State.ACTIVE) {
                Button pairBtn = button(this, getString(R.string.setup_codex_pair), false);
                pairBtn.setOnClickListener(v -> codexPairSheet());
                LinearLayout.LayoutParams pbp = wrap();
                pbp.setMargins(dp(this, 16), 0, dp(this, 16), dp(this, 14));
                rcc.addView(pairBtn, pbp);
            }
        }
        addCard(rcc);

        // Orphaned chat records without a local conversation directory can be removed here.
        final java.util.List<Sessions.Session> old = orphanedChats();
        if (!old.isEmpty()) {
            LinearLayout oc = card();
            LinearLayout r = listRow(this);
            r.setGravity(Gravity.CENTER_VERTICAL);
            r.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 12), dp(this, 14));
            LinearLayout t = column(this);
            t.addView(title(this, getString(R.string.setup_old_chats_title), 15));
            t.addView(text(this, getResources().getQuantityString(R.plurals.setup_old_chats_body, old.size(), old.size()),
                    13, MUTED));
            r.addView(t, weight1());
            r.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 22));
            r.setOnClickListener(v -> confirmSheet(this,
                    getResources().getQuantityString(R.plurals.setup_old_chats_remove, old.size(), old.size()),
                    getString(R.string.setup_old_chats_remove_body), getString(R.string.setup_remove), true, () -> {
                        ChatHub hub = ChatHub.get(this);
                        for (Sessions.Session s : old) hub.delete(s);
                        Toast.makeText(this, R.string.setup_removed, Toast.LENGTH_SHORT).show();
                        render();
                    }));
            oc.addView(r, full());
            addCard(oc);
        }

    }

    /** Bubble and chat: the bubble itself, what a tap on it does, the panel's size. */
    private void bubbleSection() {
        LinearLayout ex = card();
        ex.addView(switchRow(this, getString(R.string.setup_chat_bubble), getString(R.string.setup_chat_bubble_info),
                Prefs.bubbleEnabled(this), on -> {
            Prefs.setBubbleEnabled(this, on);
            if (on) HiddenNotice.cancel(this);
            BuddyService svc = BuddyService.get();
            if (svc != null) svc.applyBubbleSetting();
        }), full());
        ex.addView(divider(), lineParams());
        // not over Buddy's own screens (issue #73); this screen is one of them, so the change shows at once
        ex.addView(switchRow(this, getString(R.string.setup_bubble_hide_in_app), getString(R.string.setup_bubble_hide_in_app_info),
                Prefs.bubbleHideInApp(this), on -> {
            Prefs.setBubbleHideInApp(this, on);
            BuddyService svc = BuddyService.get();
            if (svc != null) svc.applyBubbleSetting();
        }), full());
        ex.addView(divider(), lineParams());
        // what a tap on the bubble does, and how big the chat panel is (issue #3)
        LinearLayout tap = column(this);
        tap.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 14));
        tap.addView(title(this, getString(R.string.setup_tap_action), 15));
        String action = Prefs.tapAction(this);
        tap.addView(segmented(this, new String[][]{{"panel", getString(R.string.setup_tap_panel)},
                {"talk", getString(R.string.setup_tap_talk)}, {"app", getString(R.string.setup_tap_app)}}, action, false, v -> {
            Prefs.setTapAction(this, v);
            render();
        }), topGap(10));
        tap.addView(text(this, getString("talk".equals(action) ? R.string.setup_tap_to_talk_info : "app".equals(action)
                ? R.string.setup_tap_app_info : R.string.setup_tap_panel_info), 13, MUTED), topGap(8));
        tap.addView(title(this, getString(R.string.setup_panel_size), 15), topGap(18));
        tap.addView(segmented(this, new String[][]{{"full", getString(R.string.setup_panel_full)},
                {"compact", getString(R.string.setup_panel_compact)}}, Prefs.panelSize(this), false, v -> {
            Prefs.setPanelSize(this, v);
            render();
        }), topGap(10));
        tap.addView(text(this, getString(R.string.setup_panel_size_info), 13, MUTED), topGap(8));
        ex.addView(tap, full());
        addCard(ex);
    }

    /** Voice: how Buddy listens and speaks, its languages, the assistant gesture, live voice. */
    private void voiceSection() {
        LinearLayout vc = card();
        vc.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 16));
        vc.addView(fieldLabel(getString(R.string.setup_voice_input), null));
        String engine = Prefs.voiceEngine(this);
        // Claude's dictation needs Claude Code signed in, ChatGPT's voice needs Codex: otherwise greyed out
        java.util.Set<String> noVoice = new java.util.HashSet<>();
        if (!SetupState.planSignedIn(this, "claude")) noVoice.add("claude");
        if (!SetupState.planSignedIn(this, "codex")) noVoice.add("chatgpt");
        vc.addView(segmented(this, new String[][]{{"phone", getString(R.string.setup_voice_phone)}, {"claude", "Claude"},
                        {"chatgpt", "ChatGPT"}},
                engine, false, v -> {
                    Prefs.setVoiceEngine(this, v);
                    render();
                }, noVoice, this::needSignIn), topGap(8));
        String engineNote = getString("claude".equals(engine) ? R.string.setup_voice_input_claude
                : "chatgpt".equals(engine) ? R.string.setup_voice_input_chatgpt : R.string.setup_voice_input_phone);
        vc.addView(text(this, engineNote, 13, MUTED), topGap(8));
        // when listening ends: the engine waits for quiet, which noise around never gives (#60)
        vc.addView(fieldLabel(getString(R.string.setup_voice_pause), null), topGap(16));
        vc.addView(segmented(this, new String[][]{{"0", getString(R.string.setup_voice_auto)},
                        {"1000", getString(R.string.rules_seconds, 1)}, {"2000", getString(R.string.rules_seconds, 2)},
                        {"3000", getString(R.string.rules_seconds, 3)}},
                String.valueOf(Prefs.voicePauseMs(this)), false, v -> {
                    Prefs.setVoicePauseMs(this, Long.parseLong(v));
                    render();
                }), topGap(8));
        vc.addView(text(this, getString(R.string.setup_voice_pause_info), 13, MUTED), topGap(8));
        vc.addView(fieldLabel(getString(R.string.setup_voice_max), null), topGap(16));
        vc.addView(segmented(this, new String[][]{{"0", getString(R.string.setup_voice_no_limit)},
                        {"60000", getString(R.string.rules_minutes, 1)}, {"120000", getString(R.string.rules_minutes, 2)},
                        {"300000", getString(R.string.rules_minutes, 5)}},
                String.valueOf(Prefs.voiceMaxMs(this)), false, v -> {
                    Prefs.setVoiceMaxMs(this, Long.parseLong(v));
                    render();
                }), topGap(8));
        vc.addView(fieldLabel(getString(R.string.setup_voice_output), null), topGap(16));
        String speech = Prefs.speechEngine(this);
        vc.addView(segmented(this, new String[][]{{"phone", getString(R.string.setup_voice_phone)}, {"chatgpt", "ChatGPT"}},
                speech, false, v -> {
            Prefs.setSpeechEngine(this, v);
            render();
        }, noVoice, this::needSignIn), topGap(8));
        vc.addView(text(this, getString("chatgpt".equals(speech) ? R.string.setup_voice_output_chatgpt
                : R.string.setup_voice_output_phone), 13, MUTED), topGap(8));
        if ("chatgpt".equals(speech)) {
            LinearLayout voices = segmented(this, CodexSpeech.VOICES, Prefs.speechVoice(this), false, v -> {
                Prefs.setSpeechVoice(this, v);
                render();
                Voice.stopSpeaking();
                Voice.speak(this, getString(R.string.setup_voice_sample));
            });
            vc.addView(voices, topGap(8));
        }
        vc.addView(fieldLabel(getString(R.string.setup_languages), Voice.languageName(Prefs.voiceLang(this))), topGap(16));
        TextView lh = text(this, getString(R.string.setup_languages_hint), 13, MUTED);
        vc.addView(lh, topGap(4));
        java.util.List<String> chosen = new java.util.ArrayList<>(java.util.Arrays.asList(Prefs.voiceLangs(this).split(",")));
        LinearLayout chipRow = null;
        int inRow = 0;
        for (String[] lang : Voice.LANGUAGES) {
            if (chipRow == null || inRow == 3) {
                chipRow = row(this);
                vc.addView(chipRow, topGap(8));
                inRow = 0;
            }
            boolean on = chosen.contains(lang[0]);
            boolean def = lang[0].equals(Prefs.voiceLang(this));
            TextView chip = text(this, (def ? "★ " : "") + lang[1], 13, on ? ACCENT_TEXT : TEXT);
            chip.setTypeface(sans(this, on ? 600 : 400));
            chip.setGravity(Gravity.CENTER);
            chip.setSingleLine(true);
            chip.setEllipsize(android.text.TextUtils.TruncateAt.END);
            chip.setPaddingRelative(dp(this, 8), dp(this, 8), dp(this, 8), dp(this, 8));
            chip.setBackground(on ? outlined(this, ACCENT_SOFT, 10, Theme.withAlpha(ACCENT, 0x66), 1)
                    : outlined(this, 0x00000000, 10, OUTLINE, 1));
            chip.setOnClickListener(v -> {
                java.util.List<String> cur = new java.util.ArrayList<>(java.util.Arrays.asList(Prefs.voiceLangs(this).split(",")));
                if (cur.contains(lang[0])) {
                    if (cur.size() == 1) return; // keep at least one
                    cur.remove(lang[0]);
                } else {
                    cur.add(lang[0]);
                }
                Prefs.setVoiceLangs(this, android.text.TextUtils.join(",", cur));
                render();
            });
            chip.setOnLongClickListener(v -> {
                java.util.List<String> cur = new java.util.ArrayList<>(java.util.Arrays.asList(Prefs.voiceLangs(this).split(",")));
                if (!cur.contains(lang[0])) cur.add(0, lang[0]);
                Prefs.setVoiceLangs(this, android.text.TextUtils.join(",", cur));
                Prefs.setVoiceLang(this, lang[0]);
                render();
                return true;
            });
            LinearLayout.LayoutParams cp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1);
            if (inRow > 0) cp.setMarginStart(dp(this, 6));
            chipRow.addView(chip, cp);
            inRow++;
        }
        while (chipRow != null && inRow++ < 3) chipRow.addView(new View(this), new LinearLayout.LayoutParams(0, 1, 1));
        // what long-pressing power does once Buddy is the phone's assistant app (AssistActivity)
        vc.addView(fieldLabel(getString(R.string.setup_assist), null), topGap(16));
        vc.addView(segmented(this, new String[][]{{"talk", getString(R.string.bubble_talk)},
                {"live", getString(R.string.live_option)}}, Prefs.assistMode(this), false, v -> {
            Prefs.setAssistMode(this, v);
            render();
        }), topGap(10));
        vc.addView(text(this, getString(R.string.setup_assist_info), 13, MUTED), topGap(8));
        vc.addView(switchRow(this, getString(R.string.setup_assist_unlocked), getString(R.string.setup_assist_unlocked_info),
                Prefs.assistUnlockedOnly(this), on -> Prefs.setAssistUnlockedOnly(this, on)), topGap(8));
        // the agent of the new chat that live voice starts from the hold menu or the power button
        vc.addView(fieldLabel(getString(R.string.setup_live_agent), null), topGap(16));
        vc.addView(segmented(this, new String[][]{{"", getString(R.string.setup_live_agent_default)},
                        {"claude", "Claude Code"}, {"codex", "Codex"}, {"opencode", "OpenCode"}, {"agy", "Antigravity"},
                        {"grok", "Grok"}, {"copilot", "Copilot"}, {"pi", "Pi"}}, Prefs.liveAgent(this), false, v -> {
                    Prefs.setLiveAgent(this, v);
                    render();
                }, notReady(), v -> {
                    Toast.makeText(this, getString(R.string.setup_set_up_first, Account.nameOf(v)), Toast.LENGTH_SHORT).show();
                    openAgent(v);
                }), topGap(10));
        vc.addView(text(this, getString(R.string.setup_live_agent_info, Account.nameOf(Prefs.backend(this))), 13, MUTED),
                topGap(8));
        vc.addView(switchRow(this, getString(R.string.setup_live_continue), getString(R.string.setup_live_continue_info),
                Prefs.liveContinue(this), on -> Prefs.setLiveContinue(this, on)), topGap(8));
        addCard(vc);

    }

    /** Safety and approvals: what agents may do in which app, notification rules, Linux tools, Buddy's own screens. */
    private void readAloudSection() {
        LinearLayout ex = card();
        // these two only do something while replies are read aloud: without it they show as off, greyed out and
        // not tappable; what the user chose is kept and comes back with it
        final boolean speak = Prefs.speakReplies(this);
        LinearLayout pauseMedia = switchRow(this, getString(R.string.setup_pause_media),
                getString(R.string.setup_pause_media_info), speak && Prefs.pauseMediaForSpeech(this),
                on -> {
                    Prefs.setPauseMediaForSpeech(this, on);
                    if (on && !NotificationWatcher.enabled(this)) { // that is how Buddy sees what plays
                        Toast.makeText(this, R.string.rules_access_off_title, Toast.LENGTH_LONG).show();
                        startActivity(new Intent(this, CheckActivity.class));
                    }
                });
        LinearLayout voiceCards = switchRow(this, getString(R.string.setup_voice_cards),
                getString(R.string.setup_voice_cards_info), speak && Prefs.voiceCards(this),
                on -> Prefs.setVoiceCards(this, on));
        for (LinearLayout r : new LinearLayout[]{pauseMedia, voiceCards}) {
            r.setAlpha(speak ? 1f : 0.4f);
            r.setEnabled(speak);
            r.setClickable(speak);
        }
        // while Buddy listens: on its own, whether replies are read aloud or not (#56)
        ex.addView(switchRow(this, getString(R.string.setup_pause_listening), getString(R.string.setup_pause_listening_info),
                Prefs.pauseMediaForListening(this), on -> {
                    Prefs.setPauseMediaForListening(this, on);
                    if (on && !NotificationWatcher.enabled(this)) { // that is how Buddy sees what plays
                        Toast.makeText(this, R.string.rules_access_off_title, Toast.LENGTH_LONG).show();
                        startActivity(new Intent(this, CheckActivity.class));
                    }
                }), full());
        ex.addView(divider(), lineParams());
        ex.addView(switchRow(this, getString(R.string.setup_read_aloud), getString(R.string.setup_read_aloud_info),
                speak, on -> {
                    Prefs.setSpeakReplies(this, on);
                    if (!on) Voice.stopSpeaking();
                    render();
                }), full());
        ex.addView(divider(), lineParams());
        ex.addView(pauseMedia, full());
        ex.addView(divider(), lineParams());
        ex.addView(voiceCards, full());
        addCard(ex);
    }


    private void safetySection() {
        LinearLayout ex = card();
        LinearLayout rules = listRow(this);
        rules.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout rt = column(this);
        rt.addView(title(this, getString(R.string.setup_rules), 15));
        rt.addView(text(this, getString(R.string.setup_rules_info), 13, MUTED), topGap(2));
        rules.addView(rt, weight1());
        int ruleCount = Rules.all(this).size();
        if (ruleCount > 0) {
            TextView rc = monoText(this, String.valueOf(ruleCount), 13, Prefs.rulesOn(this) ? ACCENT_TEXT : MUTED);
            rc.setPaddingRelative(dp(this, 12), 0, dp(this, 4), 0);
            rules.addView(rc);
        }
        rules.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 20));
        rules.setOnClickListener(v -> startActivity(new android.content.Intent(this, RulesActivity.class)));
        ex.addView(rules, full());
        ex.addView(divider(), lineParams());
        LinearLayout perms = listRow(this);
        perms.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout pt = column(this);
        pt.addView(title(this, getString(R.string.setup_app_permissions), 15));
        pt.addView(text(this, getString(R.string.setup_app_permissions_info), 13, MUTED), topGap(2));
        perms.addView(pt, weight1());
        perms.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 20));
        perms.setOnClickListener(v -> startActivity(new android.content.Intent(this, AppPermissionsActivity.class)));
        ex.addView(perms, full());
        ex.addView(divider(), lineParams());
        ex.addView(protect(switchRow(this, getString(R.string.setup_ask_new_apps),
                getString(R.string.setup_ask_new_apps_info, getString(R.string.perms_title)),
                Prefs.askNewApps(this), on -> Prefs.setAskNewApps(this, on))), full());
        ex.addView(divider(), lineParams());
        final boolean dev = Prefs.devMode(this);
        ex.addView(protect(switchRow(this, getString(R.string.setup_dev_mode), getString(R.string.setup_dev_mode_info),
                dev, on -> {
            Prefs.setDevMode(this, on);
            render();
        })), full());
        if (Linux.installed(this)) { // what is in Buddy's Linux, and the way to get files in and out of it
            ex.addView(divider(), lineParams());
            LinearLayout files = listRow(this);
            files.setGravity(Gravity.CENTER_VERTICAL);
            LinearLayout ft = column(this);
            ft.addView(title(this, getString(R.string.files_title), 15));
            ft.addView(text(this, getString(R.string.files_row_info), 13, MUTED), topGap(2));
            files.addView(ft, weight1());
            files.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 20));
            files.setOnClickListener(v -> startActivity(new android.content.Intent(this, FilesActivity.class)));
            ex.addView(files, full());
        }
        ex.addView(divider(), lineParams());
        ex.addView(protect(switchRow(this, getString(R.string.setup_agents_tap), getString(R.string.setup_agents_tap_info),
                Prefs.agentsTapBuddy(this), on -> {
            Prefs.setAgentsTapBuddy(this, on);
            render();
        })), full());
        if (dev) {
            LinearLayout.LayoutParams wp = full();
            wp.setMargins(dp(this, 12), 0, dp(this, 12), dp(this, 12));
            ex.addView(warning(this, getString(R.string.setup_dev_mode_warning)), wp);
        }
        addCard(ex);
    }

    /** Background and automation: background mode and scheduled tasks (the background browser follows). */
    private void automationSection() {
        LinearLayout ex = card();
        View bgm = navRow(R.drawable.ms_layers, getString(R.string.background_title), getString(R.string.background_row), false,
                BackgroundActivity.class);
        bgm.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(bgm, full());
        ex.addView(divider(), lineParams());
        View sch = navRow(R.drawable.ms_schedule, getString(R.string.schedules_title), getString(R.string.schedules_row), false,
                SchedulesActivity.class);
        sch.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(sch, full());
        ex.addView(divider(), lineParams());
        int saved = Routines.all(this).size();
        View rt = navRow(R.drawable.ms_replay, getString(R.string.routines_title), saved == 0 ? getString(R.string.routines_row)
                : getResources().getQuantityString(R.plurals.routines_row_saved, saved, saved), saved > 0, RoutinesActivity.class);
        rt.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(rt, full());
        addCard(ex);
    }

    /** MCP servers and skills: what agents get on top of the phone tools. */
    private void connectionsSection() {
        LinearLayout ex = card();
        View tl = toolsRow();
        tl.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(tl, full());
        ex.addView(divider(), lineParams());
        View ms = mcpRow();
        ms.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(ms, full());
        ex.addView(divider(), lineParams());
        View sk = skillsRow();
        sk.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(sk, full());
        ex.addView(divider(), lineParams());
        int paired = WebDevices.devices(this).size();
        View od = navRow(R.drawable.ms_devices, getString(R.string.web_title), !WebDevices.on(this) ? getString(R.string.web_row)
                : getResources().getQuantityString(R.plurals.web_row_paired, paired, paired), WebDevices.on(this), OtherDevicesActivity.class);
        od.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(od, full());
        addCard(ex);
    }

    /** Backup and about: backup, updates, help, the setup check. */
    private void aboutSection() {
        LinearLayout ex = card();
        View bk = navRow(R.drawable.ms_backup, getString(R.string.backup_title), getString(R.string.backup_row), false,
                BackupActivity.class);
        bk.setPaddingRelative(dp(this, 16), dp(this, 10), dp(this, 16), dp(this, 10));
        ex.addView(bk, full());
        ex.addView(divider(), lineParams());
        if (!Flavor.FDROID) { // F-Droid updates its build itself
            ex.addView(switchRow(this, getString(R.string.setup_update_notices), getString(R.string.setup_update_notices_info),
                    Prefs.updateNotices(this), on -> {
                Prefs.setUpdateNotices(this, on);
                if (!on) Updates.cancel(this);
                else Prefs.setUpdateNotified(this, ""); // notify again about a version muted before
            }), full());
            ex.addView(divider(), lineParams());
            LinearLayout upd = listRow(this);
            upd.setGravity(Gravity.CENTER_VERTICAL);
            LinearLayout ut = column(this);
            ut.addView(title(this, getString(R.string.setup_check_updates), 15));
            ut.addView(text(this, getString(R.string.setup_check_updates_info, BuildInfo.VERSION), 13, MUTED), topGap(2));
            upd.addView(ut, weight1());
            upd.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 20));
            upd.setOnClickListener(v -> Updates.showSheet(this));
            ex.addView(upd, full());
            ex.addView(divider(), lineParams());
        }
        LinearLayout help = listRow(this);
        help.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout hp = column(this);
        hp.addView(title(this, getString(R.string.setup_help), 15));
        hp.addView(text(this, getString(R.string.setup_help_info), 13, MUTED), topGap(2));
        help.addView(hp, weight1());
        help.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 20));
        help.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(
                        "https://github.com/ghorbelhamdi/buddy-android/blob/main/docs/GUIDE.md")));
            } catch (Exception ignored) {
            }
        });
        ex.addView(help, full());
        ex.addView(divider(), lineParams());
        LinearLayout check = listRow(this);
        check.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout ck = column(this);
        ck.addView(title(this, getString(R.string.check_title), 15));
        ck.addView(text(this, getString(R.string.check_info), 13, MUTED), topGap(2));
        check.addView(ck, weight1());
        check.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 20));
        check.setOnClickListener(v -> startActivity(new Intent(this, CheckActivity.class)));
        ex.addView(check, full());
        addCard(ex);
    }

    /** The version, the licences and the privacy policy. */
    private void footer() {
        TextView ver = monoText(this, "buddy " + BuildInfo.VERSION + " · " + getPackageName(), 12, MUTED);
        ver.setGravity(Gravity.CENTER);
        ver.setPaddingRelative(0, dp(this, 24), 0, 0);
        list.addView(ver, full());
        TextView lic = text(this, getString(R.string.setup_licences), 13, ACCENT_TEXT);
        lic.setGravity(Gravity.CENTER);
        lic.setPaddingRelative(0, dp(this, 8), 0, dp(this, 4));
        lic.setOnClickListener(v -> licences());
        list.addView(lic, full());
        TextView priv = text(this, getString(R.string.setup_privacy_policy), 13, ACCENT_TEXT);
        priv.setGravity(Gravity.CENTER);
        priv.setPaddingRelative(0, dp(this, 4), 0, dp(this, 8));
        priv.setOnClickListener(v -> openUrl(Ui.PRIVACY_URL));
        list.addView(priv, full());
    }

    // ------------------------------------------------------------- setup card

    private Step step(String title, String body, Boolean done, String action, View.OnClickListener l,
                      String action2, View.OnClickListener l2) {
        Step s = new Step();
        s.title = title;
        s.body = body;
        s.done = done;
        s.action = action;
        s.l = l;
        s.action2 = action2;
        s.l2 = l2;
        return s;
    }

    private void setupCard(Step[] steps) {
        int done = 0, next = -1;
        for (int i = 0; i < steps.length; i++) {
            if (Boolean.TRUE.equals(steps[i].done)) done++;
            else if (next < 0) next = i;
        }
        boolean complete = next < 0;
        boolean open = setupOpen != null ? setupOpen : !complete;

        LinearLayout c = card();
        c.setPaddingRelative(dp(this, 16), dp(this, 14), dp(this, 16), dp(this, 14));
        LinearLayout head = row(this);
        head.addView(title(this, getString(R.string.setup_card_title), 17));
        TextView n = monoText(this, done + "/5", 12, complete ? OK : ACCENT_TEXT);
        n.setTypeface(mono(this, 600));
        n.setPaddingRelative(dp(this, 8), dp(this, 2), 0, 0);
        head.addView(n, weight1());
        head.addView(icon(this, open ? R.drawable.ms_expand_less : R.drawable.ms_expand_more, MUTED, 22));
        head.setOnClickListener(v -> {
            setupOpen = !open;
            render();
        });
        c.addView(head, full());

        FrameLayout bar = new FrameLayout(this);
        bar.setBackground(rounded(this, CARD2, 3));
        View fill = new View(this);
        fill.setBackground(rounded(this, complete ? OK : ACCENT, 3));
        bar.addView(fill, new FrameLayout.LayoutParams(0, FrameLayout.LayoutParams.MATCH_PARENT));
        final int doneF = done;
        bar.post(() -> {
            FrameLayout.LayoutParams fp = (FrameLayout.LayoutParams) fill.getLayoutParams();
            fp.width = bar.getWidth() * doneF / 5;
            fill.setLayoutParams(fp);
        });
        LinearLayout.LayoutParams bp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(this, 6));
        bp.topMargin = dp(this, 10);
        c.addView(bar, bp);

        if (!complete || open) { // with setup done, the opened card still offers the guide: to pick another agent
            // or a local model the guided way. It then starts at the choice of agent, not at its last step.
            TextView guide = text(this, getString(R.string.setup_open_guide), 14, ACCENT_TEXT);
            guide.setTypeface(sans(this, 600));
            guide.setPaddingRelative(0, dp(this, 12), 0, 0);
            guide.setOnClickListener(v -> startActivity(new Intent(this, OnboardingActivity.class).putExtra("again", complete)));
            c.addView(guide);
        }
        int missing = SetupState.missing(this).size();
        if (missing > 0) { // each permission Buddy still needs, one screen after another (Check Buddy walks them)
            TextView walk = text(this, getString(R.string.walk_button, missing), 14, ACCENT_TEXT);
            walk.setTypeface(sans(this, 600));
            walk.setPaddingRelative(0, dp(this, 12), 0, 0);
            walk.setOnClickListener(v -> startActivity(new Intent(this, CheckActivity.class).putExtra("walk", true)));
            c.addView(walk);
        }
        if (!open) {
            TextView s = text(this, complete ? getString(R.string.setup_all_set)
                    : getString(R.string.setup_next_step, steps[next].title), 13, MUTED);
            s.setPaddingRelative(0, dp(this, 10), 0, 0);
            c.addView(single(s));
        } else {
            for (int i = 0; i < steps.length; i++) {
                Step st = steps[i];
                boolean isDone = Boolean.TRUE.equals(st.done), isNext = i == next;
                LinearLayout r = row(this);
                r.setGravity(Gravity.TOP);
                r.setPaddingRelative(0, dp(this, 14), 0, 0);
                FrameLayout circle = new FrameLayout(this);
                if (isDone) {
                    circle.setBackground(oval(OK));
                    ImageView ck = icon(this, R.drawable.ms_check, 0xFFFFFFFF, 16);
                    circle.addView(ck, new FrameLayout.LayoutParams(dp(this, 16), dp(this, 16), Gravity.CENTER));
                } else {
                    circle.setBackground(outlined(this, 0x00000000, 12, isNext ? ACCENT : CARD2, 2));
                    TextView num = monoText(this, String.valueOf(i + 1), 12, isNext ? ACCENT_TEXT : MUTED);
                    num.setTypeface(mono(this, 600));
                    num.setGravity(Gravity.CENTER);
                    circle.addView(num, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT,
                            FrameLayout.LayoutParams.MATCH_PARENT));
                }
                r.addView(circle, new LinearLayout.LayoutParams(dp(this, 24), dp(this, 24)));
                LinearLayout col = column(this);
                col.setPaddingRelative(dp(this, 12), dp(this, 2), 0, 0);
                TextView t = title(this, st.title, 15);
                if (!isDone && !isNext) t.setTextColor(MUTED);
                col.addView(t);
                if (isNext) {
                    TextView b = text(this, st.body, 14, MUTED);
                    b.setPaddingRelative(0, dp(this, 4), 0, 0);
                    col.addView(b);
                    if (st.action != null || st.action2 != null) {
                        LinearLayout btns = row(this);
                        if (st.action != null) {
                            Button a = button(this, st.action, true);
                            a.setOnClickListener(st.l);
                            btns.addView(a, wrap());
                        }
                        if (st.action2 != null) {
                            Button a2 = button(this, st.action2, false);
                            a2.setOnClickListener(st.l2);
                            LinearLayout.LayoutParams a2p = wrap();
                            if (st.action != null) {
                                btns.setOrientation(LinearLayout.VERTICAL); // two buttons side by side don't fit
                                btns.setGravity(Gravity.START);
                                a2p.topMargin = dp(this, 8);
                            }
                            btns.addView(a2, a2p);
                        }
                        LinearLayout.LayoutParams bt = full();
                        bt.topMargin = dp(this, 10);
                        col.addView(btns, bt);
                    }
                }
                r.addView(col, weight1());
                c.addView(r, full());
            }
        }
        LinearLayout.LayoutParams p = full();
        p.setMargins(dp(this, 16), dp(this, 14), dp(this, 16), 0);
        list.addView(c, p);
    }

    // ----------------------------------------------------------- appearance

    private View fieldLabel(String s, String right) {
        LinearLayout r = row(this);
        r.addView(title(this, s, 15), weight1());
        if (right != null) r.addView(monoText(this, right, 12, MUTED));
        return r;
    }

    private View swatches() {
        LinearLayout r = row(this);
        int current = Prefs.accent(this);
        boolean wallpaper = Prefs.accentFromWallpaper(this);
        boolean preset = wallpaper;
        for (String[] a : Theme.accents(this)) {
            int col = Theme.parse(a[0], 0xFFD97757);
            boolean on = col == current && !wallpaper;
            preset |= on;
            r.addView(swatch(col, on, 0, a[1], v -> {
                Prefs.setAccent(this, col);
                themeChanged();
            }), new LinearLayout.LayoutParams(0, dp(this, 40), 1));
        }
        if (android.os.Build.VERSION.SDK_INT >= 31) { // the phone's own accent, from the wallpaper: it follows it
            r.addView(swatch(getColor(android.R.color.system_accent1_500) | 0xFF000000, wallpaper, R.drawable.ms_image,
                    getString(R.string.setup_wallpaper_colour), v -> {
                        Prefs.setAccentFromWallpaper(this);
                        themeChanged();
                    }), new LinearLayout.LayoutParams(0, dp(this, 40), 1));
        }
        r.addView(swatch(preset ? CARD2 : current, !preset, preset ? R.drawable.ms_add : 0,
                getString(R.string.setup_custom_colour), v -> customAccent()), new LinearLayout.LayoutParams(0, dp(this, 40), 1));
        return r;
    }

    private View swatch(int color, boolean on, int iconRes, String desc, View.OnClickListener l) {
        FrameLayout f = new FrameLayout(this);
        f.setContentDescription(desc);
        FrameLayout ring = new FrameLayout(this);
        if (on) ring.setBackground(outlined(this, 0x00000000, 20, TEXT, 2));
        View dotV = new View(this);
        dotV.setBackground(oval(color));
        ring.addView(dotV, new FrameLayout.LayoutParams(dp(this, 30), dp(this, 30), Gravity.CENTER));
        if (iconRes != 0) {
            ImageView ic = icon(this, iconRes, color == CARD2 ? MUTED : 0xFFFFFFFF, 18);
            ring.addView(ic, new FrameLayout.LayoutParams(dp(this, 18), dp(this, 18), Gravity.CENTER));
        }
        f.addView(ring, new FrameLayout.LayoutParams(dp(this, 40), dp(this, 40), Gravity.CENTER));
        f.setOnClickListener(l);
        return f;
    }

    private void customAccent() {
        LinearLayout c = column(this);
        c.addView(title(this, getString(R.string.setup_custom_accent_title), 18));
        TextView s = text(this, getString(R.string.setup_custom_accent_hint), 13, MUTED);
        s.setPaddingRelative(0, dp(this, 2), 0, dp(this, 12));
        c.addView(s);
        LinearLayout r = row(this);
        final View preview = new View(this);
        preview.setBackground(oval(Prefs.accent(this)));
        r.addView(preview, new LinearLayout.LayoutParams(dp(this, 40), dp(this, 40)));
        final EditText et = new EditText(this);
        et.setText(Theme.hex(Prefs.accent(this)));
        et.setTextColor(TEXT);
        et.setTypeface(mono(this, 400));
        et.setTextSize(15);
        et.setSingleLine(true);
        et.setPaddingRelative(dp(this, 12), dp(this, 10), dp(this, 12), dp(this, 10));
        et.setBackground(outlined(this, BG, 12, OUTLINE, 1));
        LinearLayout.LayoutParams ep = weight1();
        ep.setMarginStart(dp(this, 12));
        r.addView(et, ep);
        Button apply = button(this, getString(R.string.setup_apply), true);
        LinearLayout.LayoutParams app = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(this, 44));
        app.setMarginStart(dp(this, 8));
        r.addView(apply, app);
        c.addView(r, full());
        et.addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence x, int a, int b, int d) {
            }

            @Override
            public void onTextChanged(CharSequence x, int a, int b, int d) {
            }

            @Override
            public void afterTextChanged(Editable e) {
                String h = e.toString().trim();
                boolean ok = h.replace("#", "").length() == 6;
                int col = ok ? Theme.parse(h, 0) : 0;
                ok &= col != 0;
                preview.setBackground(oval(ok ? col : CARD2));
                apply.setEnabled(ok);
                apply.setAlpha(ok ? 1f : 0.4f);
            }
        });
        final Dialog d = bottomSheet(this, c);
        apply.setOnClickListener(v -> {
            int col = Theme.parse(et.getText().toString().trim(), 0);
            if (col == 0) return;
            d.dismiss();
            Prefs.setAccent(this, col);
            themeChanged();
        });
        d.show();
    }

    // ------------------------------------------------------- download server

    /** "Default", "USTC · Mainland China", or the user's own address. */
    private String mirrorLabel(Mirrors.M m) {
        if (m.id.isEmpty()) return getString(R.string.setup_mirror_default);
        if (Mirrors.CUSTOM.equals(m.id)) return m.alpine;
        return m.name + " · " + getString(m.region);
    }

    private void chooseMirror(String id) {
        Prefs.setMirror(this, id);
        new Thread(() -> Mirrors.apply(getApplicationContext())).start();
        render();
    }

    /** The servers to pick from: the default, the mirrors by country, the user's own. */
    private void mirrorSheet() {
        LinearLayout c = column(this);
        c.addView(title(this, getString(R.string.setup_mirror), 18));
        TextView info = text(this, getString(R.string.setup_mirror_info), 13, MUTED);
        info.setPaddingRelative(0, dp(this, 4), 0, dp(this, 8));
        c.addView(info);
        final Dialog[] d = new Dialog[1];
        final String now = Mirrors.current(this).id;
        for (Mirrors.M m : Mirrors.ALL) {
            String sub = m.id.isEmpty() ? getString(R.string.setup_mirror_default_sub)
                    : getString(m.region) + (m.npm.isEmpty() ? "" : " · npm: " + Uri.parse(m.npm).getHost());
            c.addView(mirrorChoice(m.id.isEmpty() ? getString(R.string.setup_mirror_default) : m.name, sub, m.id.equals(now), v -> {
                d[0].dismiss();
                chooseMirror(m.id);
            }), full());
        }
        String own = Prefs.mirrorCustom(this, false);
        c.addView(mirrorChoice(getString(R.string.setup_mirror_custom), own.isEmpty()
                ? getString(R.string.setup_mirror_custom_sub) : own, Mirrors.CUSTOM.equals(now), v -> {
            d[0].dismiss();
            customMirror();
        }), full());
        d[0] = bottomSheet(this, c);
        d[0].show();
    }

    private View mirrorChoice(String name, String sub, boolean on, View.OnClickListener l) {
        LinearLayout r = row(this);
        r.setGravity(Gravity.CENTER_VERTICAL);
        r.setPaddingRelative(dp(this, 4), dp(this, 10), dp(this, 4), dp(this, 10));
        r.setBackgroundResource(ripple(this, false));
        LinearLayout t = column(this);
        t.addView(title(this, name, 15));
        TextView s = text(this, sub, 13, MUTED);
        s.setMaxLines(2);
        s.setEllipsize(android.text.TextUtils.TruncateAt.END);
        t.addView(s);
        r.addView(t, weight1());
        if (on) r.addView(icon(this, R.drawable.ms_check, ACCENT, 22));
        r.setOnClickListener(l);
        return r;
    }

    /** The user's own server: an Alpine mirror's address and, if they have one, an npm registry. */
    private void customMirror() {
        LinearLayout c = column(this);
        c.addView(title(this, getString(R.string.setup_mirror_custom), 18));
        c.addView(fieldLabel(getString(R.string.setup_mirror_custom_alpine), null), topGap(12));
        final EditText alpine = mirrorField(Prefs.mirrorCustom(this, false), "https://mirror.example.org/alpine");
        c.addView(alpine, topGap(6));
        c.addView(text(this, getString(R.string.setup_mirror_custom_alpine_hint), 13, MUTED), topGap(6));
        c.addView(fieldLabel(getString(R.string.setup_mirror_custom_npm), null), topGap(16));
        final EditText npm = mirrorField(Prefs.mirrorCustom(this, true), "https://registry.npmjs.org/");
        c.addView(npm, topGap(6));
        Button apply = button(this, getString(R.string.setup_apply), true);
        LinearLayout.LayoutParams ap = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(this, 44));
        ap.topMargin = dp(this, 16);
        c.addView(apply, ap);
        final Dialog d = bottomSheet(this, c);
        apply.setOnClickListener(v -> {
            String a = Mirrors.address(alpine.getText().toString());
            String typedNpm = npm.getText().toString().trim();
            String n = typedNpm.isEmpty() ? "" : Mirrors.address(typedNpm);
            if (a == null || n == null) {
                Toast.makeText(this, R.string.setup_mirror_custom_bad, Toast.LENGTH_LONG).show();
                return;
            }
            d.dismiss();
            Prefs.setMirrorCustom(this, a, n.isEmpty() ? "" : n + "/");
            chooseMirror(Mirrors.CUSTOM);
        });
        d.show();
    }

    private EditText mirrorField(String value, String hint) {
        EditText et = new EditText(this);
        et.setText(value);
        et.setHint(hint);
        et.setHintTextColor(MUTED);
        et.setTextColor(TEXT);
        et.setTypeface(mono(this, 400));
        et.setTextSize(14);
        et.setSingleLine(true);
        et.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        et.setPaddingRelative(dp(this, 12), dp(this, 10), dp(this, 12), dp(this, 10));
        et.setBackground(outlined(this, BG, 12, OUTLINE, 1));
        return et;
    }

    // ---------------------------------------------------------------- helpers

    private LinearLayout card() {
        LinearLayout c = column(this);
        c.setBackground(rounded(this, CARD, 20));
        c.setClipToOutline(true);
        return c;
    }

    private void addCard(View c) {
        LinearLayout.LayoutParams p = full();
        p.setMargins(dp(this, 16), dp(this, 4), dp(this, 16), 0);
        list.addView(c, p);
    }

    private View divider() {
        View v = new View(this);
        v.setBackgroundColor(LINE);
        return v;
    }

    private LinearLayout.LayoutParams lineParams() {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(this, 1));
        p.leftMargin = p.rightMargin = dp(this, 16);
        return p;
    }

    private LinearLayout.LayoutParams topGap(int dpv) {
        LinearLayout.LayoutParams p = full();
        p.topMargin = dp(this, dpv);
        return p;
    }

    /** Chat records with messages but no local conversation directory. */
    /** A fresh pairing code for the Codex session, to enter in ChatGPT on a phone or a computer. */
    /** The background browser (Browser): the switch, its state, the user's own tab and the sites it's signed in to. */
    private void browserSection() {
        browserShown = Browser.state + Browser.detail;
        list.addView(sectionLabel(this, getString(R.string.browser_section)));
        LinearLayout bc = card();
        bc.addView(switchRow(this, getString(R.string.browser_switch), Ui.downloadNote(this, getString(R.string.browser_switch_info)),
                Prefs.browser(this), on -> {
            Prefs.setBrowser(this, on);
            if (on) Browser.install(this); // the download, now rather than in the middle of a task
            else new Thread(Browser::stop).start();
            render();
        }), full());
        if (Prefs.browser(this)) {
            LinearLayout st = row(this);
            st.setPaddingRelative(dp(this, 16), 0, dp(this, 16), dp(this, 12));
            Browser.State bs = Browser.state;
            boolean busy = bs == Browser.State.INSTALLING || bs == Browser.State.STARTING;
            st.addView(dot(this, bs == Browser.State.READY ? OK : bs == Browser.State.ERROR ? ERR : busy ? ACCENT : MUTED, 8));
            TextView stt = monoText(this, bs == Browser.State.ERROR ? Browser.detail
                    : getString(bs == Browser.State.INSTALLING ? R.string.browser_state_installing
                    : bs == Browser.State.STARTING ? R.string.browser_state_starting
                    : bs == Browser.State.READY ? R.string.browser_state_running
                    : Browser.installed(this) ? R.string.browser_state_idle : R.string.browser_state_not_installed),
                    12, bs == Browser.State.ERROR ? ERR : MUTED);
            stt.setPaddingRelative(dp(this, 8), 0, 0, 0);
            st.addView(stt, weight1());
            bc.addView(st, full());
            LinearLayout how = column(this);
            how.setPaddingRelative(dp(this, 16), 0, dp(this, 16), dp(this, 16));
            how.addView(text(this, getString(R.string.browser_sign_in_help), 13, MUTED));
            LinearLayout btns = row(this);
            Button open = button(this, getString(R.string.browser_open), false);
            open.setOnClickListener(v -> startActivity(new Intent(this, BrowserActivity.class).putExtra("key", Browser.USER)));
            btns.addView(open, new LinearLayout.LayoutParams(0, dp(this, 44), 1));
            how.addView(btns, topGap(12));
            Button wipe = button(this, getString(R.string.browser_wipe), false);
            wipe.setTextColor(ERR);
            wipe.setOnClickListener(v -> confirmSheet(this, getString(R.string.browser_wipe_title),
                    getString(R.string.browser_wipe_body), getString(R.string.browser_wipe_action), true, () -> new Thread(() -> {
                        Browser.wipe(this);
                        runOnUiThread(() -> Toast.makeText(this, R.string.browser_wiped, Toast.LENGTH_SHORT).show());
                    }).start()));
            LinearLayout.LayoutParams wp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, dp(this, 44));
            wp.topMargin = dp(this, 8);
            how.addView(wipe, wp);
            bc.addView(how, full());
        }
        addCard(bc);
    }

    private void codexPairSheet() {
        LinearLayout c = column(this);
        c.addView(title(this, getString(R.string.setup_codex_pair), 18));
        TextView code = monoText(this, "…", 34, TEXT);
        code.setTypeface(mono(this, 600));
        code.setLetterSpacing(0.08f);
        code.setTextIsSelectable(true);
        code.setGravity(Gravity.CENTER);
        code.setPaddingRelative(dp(this, 12), dp(this, 18), dp(this, 12), dp(this, 18));
        code.setBackground(rounded(this, BG, 16));
        LinearLayout.LayoutParams cp = full();
        cp.topMargin = dp(this, 14);
        c.addView(code, cp);
        TextView how = text(this, getString(R.string.codex_pair_getting), 13, MUTED);
        how.setPaddingRelative(0, dp(this, 12), 0, 0);
        c.addView(how);
        LinearLayout btns = row(this);
        Button close = button(this, getString(R.string.terminal_close), false);
        Button copyCode = button(this, getString(R.string.signin_copy_code), true);
        copyCode.setEnabled(false);
        btns.addView(close, new LinearLayout.LayoutParams(0, dp(this, 44), 1));
        LinearLayout.LayoutParams ccp = new LinearLayout.LayoutParams(0, dp(this, 44), 1);
        ccp.setMarginStart(dp(this, 10));
        btns.addView(copyCode, ccp);
        LinearLayout.LayoutParams bp = full();
        bp.topMargin = dp(this, 16);
        c.addView(btns, bp);
        Dialog d = bottomSheet(this, c);
        close.setOnClickListener(v -> d.dismiss());
        d.show();
        CodexRemote.pair((json, why) -> {
            if (isFinishing() || isDestroyed() || !d.isShowing()) return;
            if (json == null) {
                d.dismiss();
                Toast.makeText(this, getString(R.string.codex_pair_failed, why), Toast.LENGTH_LONG).show();
                return;
            }
            String manual = json.optString("manualPairingCode");
            long until = json.optLong("expiresAt") * 1000;
            if (until <= System.currentTimeMillis()) until = System.currentTimeMillis() + 10 * 60_000;
            code.setText(manual);
            how.setText(getString(R.string.codex_pair_text,
                    android.text.format.DateFormat.getTimeFormat(this).format(new java.util.Date(until))));
            copyCode.setEnabled(true);
            copyCode.setOnClickListener(v -> {
                getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("Codex pairing code", manual));
                Toast.makeText(this, R.string.signin_code_copied, Toast.LENGTH_SHORT).show();
            });
        });
    }

    private java.util.List<Sessions.Session> orphanedChats() {
        java.util.List<Sessions.Session> out = new java.util.ArrayList<>();
        if (!Linux.installed(this)) return out;
        java.io.File dir = new java.io.File(Linux.root(this), "root/.buddy/sessions");
        for (Sessions.Session s : ChatHub.get(this).sessions.all) {
            if (!s.messages.isEmpty() && !s.running && !new java.io.File(dir, s.id).isDirectory()) out.add(s);
        }
        return out;
    }

    /** The bundled components (third_party/ in the repo, packed into the APK) and their licence texts. */
    private void licences() {
        StringBuilder sb = new StringBuilder();
        for (String f : new String[]{"README.md", "proot-LICENSE.txt", "talloc-LICENSE.txt", "libandroid-shmem-LICENSE.txt"}) {
            try (java.io.InputStream in = getAssets().open("third_party/" + f)) {
                java.io.ByteArrayOutputStream o = new java.io.ByteArrayOutputStream();
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) > 0) o.write(buf, 0, n);
                if (sb.length() > 0) sb.append("\n\n──────── ").append(f).append(" ────────\n\n");
                sb.append(o.toString("UTF-8"));
            } catch (Exception ignored) {
            }
        }
        ScrollView sv = new ScrollView(this);
        TextView t = monoText(this, sb.toString(), 11, TEXT);
        t.setTextIsSelectable(true);
        sv.addView(t);
        LinearLayout c = column(this);
        c.addView(title(this, getString(R.string.setup_licences), 18));
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT,
                (int) (getResources().getDisplayMetrics().heightPixels * 0.6f));
        sp.topMargin = dp(this, 10);
        c.addView(sv, sp);
        bottomSheet(this, c).show();
    }

    private void openAgent(String agent) {
        startActivity(new Intent(this, SignInActivity.class).putExtra("agent", agent));
    }

    /** Which agent the "phone tools in your own sessions" command is for. */

    /** Agents that can't answer chats yet (not installed or not signed in): greyed out in pickers. */
    private java.util.Set<String> notReady() {
        java.util.Set<String> s = new java.util.HashSet<>();
        for (Account a : Account.ALL) if (!SetupState.signedIn(this, a.agent)) s.add(a.agent);
        return s;
    }

    /** A greyed-out voice option was tapped: say which agent it needs, and offer to set it up. */
    private void needSignIn(String option) {
        String agent = "claude".equals(option) ? "claude" : "codex";
        confirmSheet(this, getString(R.string.setup_sign_in_first, Account.nameOf(agent)),
                getString("claude".equals(option) ? R.string.setup_needs_claude : R.string.setup_needs_chatgpt,
                        Account.nameOf(agent)),
                getString(R.string.setup_set_up_agent, Account.nameOf(agent)), false, () -> openAgent(agent));
    }

    /**
     * Another agent becomes the default brain; its own step asks to install it if needed. If it can use the saved key
     * it also gets that key, unless it's on its plan: nobody asked to bill the key instead.
     */
    private void useInstead(String agent, Providers.P misfit) {
        Prefs.setBackend(this, agent);
        Providers.P key = misfit == null || Providers.forAgent(agent).isEmpty() ? null : Providers.forAgent(agent).get(0);
        if (key != null && key.fits(agent) && ("opencode".equals(agent) || !SetupState.ownModels(this, agent))) {
            Prefs.setAgentDefault(this, agent, Providers.ref(key, key.defaultModel()));
            ChatHub.get(this).changed();
        }
        Toast.makeText(this, getString(R.string.setup_default_brain_set, Account.nameOf(agent)), Toast.LENGTH_LONG).show();
        render();
    }

    /** Pick another agent that's ready as the default brain (the setup card, when the default one isn't signed in). */
    private void switchDefaultSheet(java.util.List<String> ready, Providers.P key) {
        LinearLayout c = column(this);
        TextView h = title(this, getString(R.string.setup_switch_default_title), 18);
        h.setPaddingRelative(0, 0, 0, dp(this, 8));
        c.addView(h);
        final android.app.Dialog[] d = new android.app.Dialog[1];
        for (String agent : ready) {
            Account a = Account.of(agent);
            LinearLayout r = row(this);
            r.setPaddingRelative(dp(this, 4), dp(this, 12), dp(this, 4), dp(this, 12));
            r.setBackgroundResource(ripple(this, false));
            r.addView(agentTile(this, agent));
            LinearLayout t = column(this);
            t.setPaddingRelative(dp(this, 14), 0, 0, 0);
            t.addView(title(this, a.name(), 15));
            t.addView(text(this, a.tagline(), 13, MUTED));
            r.addView(t, weight1());
            r.setOnClickListener(v -> {
                d[0].dismiss();
                useInstead(agent, key);
            });
            c.addView(r, full());
        }
        d[0] = bottomSheet(this, c);
        d[0].show();
    }

    /** Settings → MCP servers: the user's own servers, whose tools the agents get next to the phone's. */
    private View mcpRow() {
        List<String> names = new ArrayList<>();
        for (McpServers.S s : McpServers.all()) if (s.on) names.add(s.id);
        return navRow(R.drawable.ms_layers, getString(R.string.mcp_title), names.isEmpty()
                ? getString(R.string.mcp_row_none) : android.text.TextUtils.join(", ", names), !names.isEmpty(),
                McpServersActivity.class);
    }

    /** Settings → Tools: every phone tool, each with a switch (ToolsActivity). */
    private View toolsRow() {
        int on = 0, all = 0;
        for (String[] g : ToolSwitch.GROUPS) {
            for (int i = 1; i < g.length; i++) {
                all++;
                if (ToolSwitch.on(this, g[i])) on++;
            }
        }
        return navRow(R.drawable.ms_tune, getString(R.string.tools_title), getString(R.string.tools_row, on, all),
                on == all, ToolsActivity.class);
    }

    /** Settings → Skills: instructions the agents share. */
    private View skillsRow() {
        List<String> names = new ArrayList<>();
        if (Linux.installed(this)) for (Skills.Skill s : Skills.all(this)) names.add("/" + s.name);
        return navRow(R.drawable.ms_auto_awesome, getString(R.string.skills_title), names.isEmpty()
                ? getString(R.string.skills_row_none) : android.text.TextUtils.join(" ", names), !names.isEmpty(),
                SkillsActivity.class);
    }

    private View navRow(int iconRes, String title, String sub, boolean on, Class<?> screen) {
        LinearLayout r = row(this);
        r.setPaddingRelative(0, dp(this, 10), 0, dp(this, 10));
        r.setBackgroundResource(ripple(this, false));
        FrameLayout ic = new FrameLayout(this);
        ic.setBackground(rounded(this, CARD2, 12));
        ic.addView(icon(this, iconRes, MUTED, 22), new FrameLayout.LayoutParams(dp(this, 22), dp(this, 22), Gravity.CENTER));
        r.addView(ic, new LinearLayout.LayoutParams(dp(this, 40), dp(this, 40)));
        LinearLayout t = column(this);
        t.setPaddingRelative(dp(this, 12), 0, dp(this, 8), 0);
        t.addView(title(this, title, 15));
        t.addView(single(monoText(this, sub, 12, on ? OK : MUTED)));
        r.addView(t, weight1());
        r.addView(icon(this, R.drawable.ms_chevron_right, MUTED, 22));
        r.setOnClickListener(v -> startActivity(new Intent(this, screen)));
        return r;
    }

    private void openAppInfo(String pkg) {
        startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + pkg)));
    }

    private void openUrl(String url) {
        Ui.openLink(this, url);
    }
}
