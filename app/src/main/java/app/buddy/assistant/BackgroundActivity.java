package app.buddy.assistant;

import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import static app.buddy.assistant.Ui.*;

/** Settings → Background mode: Shizuku starts Buddy's helper as Android shell UID. */
public class BackgroundActivity extends Screen {
    private LinearLayout body;
    private String screenError = "";
    private volatile Boolean helperAlive;
    private boolean helperCheckInFlight;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout root = column(this);
        root.setBackgroundColor(BG);
        LinearLayout top = row(this);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPaddingRelative(dp(this, 4), dp(this, 4), dp(this, 16), dp(this, 4));
        ImageButton back = iconButton(this, R.drawable.ms_arrow_back, getString(R.string.perms_back));
        back.setLayoutParams(new LinearLayout.LayoutParams(dp(this, 44), dp(this, 44)));
        back.setOnClickListener(v -> finish());
        top.addView(back);
        TextView heading = title(this, getString(R.string.background_title), 18);
        heading.setPaddingRelative(dp(this, 6), 0, 0, 0);
        top.addView(heading, weight1());
        root.addView(top, full());
        ScrollView scroll = new ScrollView(this);
        body = column(this);
        body.setPaddingRelative(dp(this, 20), dp(this, 4), dp(this, 20), dp(this, 32));
        scroll.addView(body);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(BG);
        frame.setFitsSystemWindows(true);
        frame.addView(root);
        setContentView(protect(frame));
    }

    @Override protected void onResume() {
        super.onResume();
        try {
            ShizukuBridge.register();
        } catch (Throwable t) {
            screenError = "Shizuku initialization: " + t.getClass().getSimpleName() + ": " + String.valueOf(t.getMessage());
        }
        helperAlive = null;
        render();
    }

    private LinearLayout.LayoutParams gap(int top) {
        LinearLayout.LayoutParams p = full();
        p.topMargin = dp(this, top);
        return p;
    }

    private LinearLayout.LayoutParams big(int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, dp(this, 52));
        p.topMargin = dp(this, top);
        return p;
    }

    private void render() {
        if (body == null || isFinishing() || isDestroyed()) return;
        try {
            renderContent();
        } catch (Throwable t) {
            screenError = "Ошибка экрана фонового режима: " + t.getClass().getSimpleName() + ": " + String.valueOf(t.getMessage());
            renderFailure();
        }
    }

    private void renderFailure() {
        try {
            body.removeAllViews();
            body.addView(title(this, "Не удалось открыть настройки фонового режима", 17), full());
            body.addView(text(this, screenError + "\n\nПроверьте запуск Shizuku через USB ADB. Сам экран должен открываться и без Shizuku.", 13, ERR), gap(12));
            Button retry = button(this, "Повторить", true);
            retry.setOnClickListener(v -> { screenError = ""; render(); });
            body.addView(retry, big(12));
        } catch (Throwable ignored) {
            android.util.Log.e("BuddyBackground", "Could not render background error screen", ignored);
        }
    }

    private void checkHelperHealthAsync() {
        if (helperCheckInFlight || isFinishing() || isDestroyed()) return;
        helperCheckInFlight = true;
        final android.content.Context app = getApplicationContext();
        new Thread(() -> {
            boolean alive;
            try {
                alive = Background.alive(app);
            } catch (Throwable t) {
                android.util.Log.e("BuddyBackground", "Helper health check failed", t);
                alive = false;
            }
            final boolean result = alive;
            runOnUiThread(() -> {
                helperCheckInFlight = false;
                if (isFinishing() || isDestroyed()) return;
                helperAlive = result;
                render();
            });
        }, "buddy-background-health").start();
    }

    private void renderContent() {
        body.removeAllViews();
        if (!screenError.isEmpty()) body.addView(text(this, screenError, 12, ERR), gap(6));
        body.addView(text(this,
                "Фоновый режим даёт каждому агенту отдельный скрытый экран. Вы можете продолжать пользоваться телефоном.",
                14, TEXT), full());
        body.addView(title(this, "Подключение Shizuku", 16), gap(18));

        boolean available = ShizukuBridge.available();
        boolean permission = ShizukuBridge.hasPermission();
        boolean alive = Boolean.TRUE.equals(helperAlive);
        if (helperAlive == null) checkHelperHealthAsync();
        int uid = ShizukuBridge.serverUid();
        String state = !available ? "Shizuku не запущен."
                : !permission ? "Shizuku запущен, но Buddy ещё не получил разрешение."
                : alive ? "Фоновый модуль Buddy запущен."
                : "Shizuku готов. Фоновый модуль Buddy остановлен.";
        body.addView(text(this, state, 14, alive ? OK : available ? TEXT : ERR), gap(6));
        if (available) body.addView(text(this, "Shizuku identity UID: " + uid
                + (uid == 2000 ? " (ADB shell)" : uid == 0 ? " (root)" : " (неподдерживаемый режим)"), 12, MUTED), gap(4));

        Button open = button(this, "Открыть Shizuku", false);
        open.setOnClickListener(v -> openShizuku());
        body.addView(open, big(16));

        if (available && !permission) {
            Button grant = button(this, "Разрешить доступ Buddy", true);
            grant.setOnClickListener(v -> {
                ShizukuBridge.requestPermission();
                body.postDelayed(this::render, 900);
            });
            body.addView(grant, big(8));
        }

        if (available && permission && !alive) {
            Button start = button(this, "Запустить фоновый модуль Buddy", true);
            start.setOnClickListener(v -> {
                start.setEnabled(false);
                start.setText("Запуск…");
                ShizukuBridge.start(this, error -> runOnUiThread(() -> {
                    if (error == null) {
                        helperAlive = null;
                        Prefs.setBackgroundPaired(this, true);
                        render();
                    } else {
                        android.widget.Toast.makeText(this, error, android.widget.Toast.LENGTH_LONG).show();
                        render();
                        body.addView(text(this, error, 13, ERR), gap(8));
                    }
                }));
            });
            body.addView(start, big(8));
        }

        if (alive) {
            Button stop = button(this, "Остановить модуль", false);
            stop.setOnClickListener(v -> {
                Background.stopHelper(this);
                helperAlive = null;
                body.postDelayed(this::render, 700);
            });
            body.addView(stop, big(8));
        }

        body.addView(title(this, "Первоначальная настройка на Android 10", 16), gap(22));
        body.addView(text(this,
                "1. Установите приложение Shizuku на телефон и откройте его.\n"
                + "2. В настройках Android включите «Для разработчиков» и «Отладку по USB».\n"
                + "3. Подключите POCO M3 к другому Android-телефону через USB-OTG. На втором телефоне откройте ADB-приложение (например, Bugjaeger), выберите POCO и подтвердите запрос «Разрешить отладку по USB» на POCO.\n"
                + "4. В Shizuku на POCO откройте запуск через USB/ADB. Команду, которую показывает Shizuku, выполните в интерактивной оболочке ADB-приложения на втором телефоне. На POCO вручную вводить команды не нужно.\n"
                + "5. Вернитесь сюда, откройте Shizuku и выдайте Buddy разрешение.\n"
                + "6. Нажмите «Запустить фоновый модуль Buddy». Дальше модулем управляет сама Buddy.",
                13, TEXT), gap(8));
        body.addView(text(this,
                "Важно: на нерутированном Android 10 Buddy не может самостоятельно запустить Shizuku. Второй Android-телефон с ADB-приложением нужен для запуска Shizuku после перезагрузки POCO. На POCO не требуется вводить команды. При запуске через ADB Shizuku обычно работает с UID shell 2000, а не с root-доступом.",
                12, MUTED), gap(12));

        body.addView(title(this, "Настройки фонового режима", 16), gap(20));
        LinearLayout defaultSwitch = switchRow(this, getString(R.string.background_default),
                getString(R.string.background_default_info), Prefs.backgroundDefault(this),
                on -> Prefs.setBackgroundDefault(this, on));
        defaultSwitch.setPaddingRelative(dp(this, 4), dp(this, 12), dp(this, 4), dp(this, 12));
        body.addView(defaultSwitch, full());

        LinearLayout mute = switchRow(this, getString(R.string.background_mute),
                getString(R.string.background_mute_info), Prefs.muteHidden(this), on -> {
                    Prefs.setMuteHidden(this, on);
                    HiddenMute.check(this);
                });
        mute.setPaddingRelative(dp(this, 4), dp(this, 12), dp(this, 4), dp(this, 12));
        body.addView(mute, full());

        TextView shellTitle = sectionLabel(this, getString(R.string.background_shell));
        body.addView(shellTitle, gap(18));
        final LinearLayout[] ask = new LinearLayout[1];
        LinearLayout shell = switchRow(this, getString(R.string.background_shell_switch),
                getString(R.string.background_shell_info), Prefs.phoneShell(this), on -> {
                    Prefs.setPhoneShell(this, on);
                    ask[0].setVisibility(on ? View.VISIBLE : View.GONE);
                });
        shell.setPaddingRelative(dp(this, 4), dp(this, 8), dp(this, 4), dp(this, 12));
        body.addView(shell, full());
        ask[0] = switchRow(this, getString(R.string.background_shell_ask),
                getString(R.string.background_shell_ask_info), Prefs.phoneShellAsk(this),
                on -> Prefs.setPhoneShellAsk(this, on));
        ask[0].setPaddingRelative(dp(this, 4), dp(this, 8), dp(this, 4), dp(this, 12));
        ask[0].setVisibility(Prefs.phoneShell(this) ? View.VISIBLE : View.GONE);
        body.addView(ask[0], full());

        Button remove = button(this, getString(R.string.background_remove), false);
        remove.setOnClickListener(v -> confirmSheet(this, getString(R.string.background_remove),
                "Остановить фоновый модуль Buddy и сбросить локальную настройку Shizuku?",
                getString(R.string.background_remove), true, () -> {
                    Background.remove(this);
                    render();
                }));
        body.addView(remove, big(16));
    }

    private void openShizuku() {
        Intent launch = getPackageManager().getLaunchIntentForPackage("moe.shizuku.privileged.api");
        if (launch != null) {
            startActivity(launch);
        } else {
            startActivity(new Intent(Intent.ACTION_VIEW,
                    Uri.parse("https://github.com/RikkaApps/Shizuku/releases")));
        }
    }
}
