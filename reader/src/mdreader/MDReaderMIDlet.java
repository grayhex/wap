package mdreader;

import javax.microedition.lcdui.Alert;
import javax.microedition.lcdui.AlertType;
import javax.microedition.lcdui.ChoiceGroup;
import javax.microedition.lcdui.Choice;
import javax.microedition.lcdui.Command;
import javax.microedition.lcdui.CommandListener;
import javax.microedition.lcdui.Display;
import javax.microedition.lcdui.Displayable;
import javax.microedition.lcdui.Form;
import javax.microedition.lcdui.List;
import javax.microedition.lcdui.TextBox;
import javax.microedition.lcdui.TextField;
import javax.microedition.midlet.MIDlet;

/** Точка входа и все экраны, кроме самого чтения. */
public class MDReaderMIDlet extends MIDlet implements CommandListener {

    private Display display;
    private Settings settings;
    private ReaderCanvas reader;

    private List menu;
    private List toc;
    private TextBox gotoBox;
    private Form settingsForm;
    private ChoiceGroup cgFont;
    private ChoiceGroup cgScheme;
    private ChoiceGroup cgView;

    private final Command cmdBack = new Command(Strings.BACK, Command.BACK, 2);
    private final Command cmdOk = new Command(Strings.OK, Command.OK, 1);

    protected void startApp() {
        if (display == null) {
            display = Display.getDisplay(this);
            settings = Settings.load();
            reader = new ReaderCanvas(this, settings);

            try {
                reader.setBook(new Book(), settings.position, settings.skip);
            } catch (java.io.IOException e) {
                error(Strings.READ_ERROR);
                return;
            }
        }
        display.setCurrent(reader);
    }

    public void scroll() {
        display.callSerially(new Runnable() {
            public void run() {
                if (reader.isAutoScroll()) reader.lineDown();
            }
        });
    }

    protected void pauseApp() {
        if (reader != null) {
            reader.stopAutoScroll();
            savePosition();
        }
    }

    protected void destroyApp(boolean unconditional) {
        if (reader != null) {
            reader.stopAutoScroll();
            savePosition();
        }
    }

    public void exit() {
        destroyApp(true);
        notifyDestroyed();
    }

    // ------------------------------------------------------------------ книги

    private void savePosition() {
        if (reader != null && reader.book() != null) {
            settings.position = reader.position();
            settings.skip = reader.skip();
            settings.save();
        }
    }

    private void error(String msg) {
        Alert a = new Alert(Strings.ERROR, msg, null, AlertType.ERROR);
        a.setTimeout(3000);
        display.setCurrent(a, reader);
    }

    // ------------------------------------------------------------------ меню

    public void showMenu() {
        if (reader.book() == null) { exit(); return; }
        reader.stopAutoScroll();
        savePosition();
        menu = new List(reader.book().name(), List.IMPLICIT);
        menu.append(Strings.RESUME, null);
        menu.append(Strings.CONTENTS, null);
        menu.append(Strings.GOTO_PERCENT, null);
        menu.append("К началу", null);
        menu.append(Strings.SETTINGS, null);
        menu.append(Strings.AUTOSCROLL, null);
        menu.append(Strings.ABOUT, null);
        menu.append(Strings.EXIT, null);
        menu.addCommand(cmdBack);
        menu.setCommandListener(this);
        display.setCurrent(menu);
    }

    private void showToc() {
        Book b = reader.book();
        toc = new List(Strings.CONTENTS, List.IMPLICIT);
        for (int i = 0; i < b.names.length; i++) toc.append(b.names[i], null);
        toc.addCommand(cmdBack);
        toc.setCommandListener(this);
        display.setCurrent(toc);
    }

    private void showGoto() {
        gotoBox = new TextBox(Strings.GOTO_TITLE, String.valueOf(reader.book().percent(reader.position())), 3, TextField.NUMERIC);
        gotoBox.addCommand(cmdOk);
        gotoBox.addCommand(cmdBack);
        gotoBox.setCommandListener(this);
        display.setCurrent(gotoBox);
    }

    private void showSettings() {
        settingsForm = new Form(Strings.SETTINGS);
        cgFont = new ChoiceGroup(Strings.FONT, Choice.EXCLUSIVE, Strings.FONT_SIZES, null);
        cgFont.setSelectedIndex(settings.fontSize, true);
        cgScheme = new ChoiceGroup(Strings.THEME, Choice.EXCLUSIVE, Strings.THEMES, null);
        cgScheme.setSelectedIndex(settings.scheme, true);
        cgView = new ChoiceGroup(Strings.VIEW, Choice.MULTIPLE, Strings.VIEW_OPTIONS, null);
        cgView.setSelectedIndex(0, settings.fullScreen);
        cgView.setSelectedIndex(1, settings.showStatus);

        settingsForm.append(cgFont);
        settingsForm.append(cgScheme);
        settingsForm.append(cgView);
        settingsForm.addCommand(cmdOk);
        settingsForm.addCommand(cmdBack);
        settingsForm.setCommandListener(this);
        display.setCurrent(settingsForm);
    }

    private void applySettings() {
        settings.fontSize = cgFont.getSelectedIndex();
        settings.scheme = cgScheme.getSelectedIndex();
        settings.fullScreen = cgView.isSelected(0);
        settings.showStatus = cgView.isSelected(1);
        settings.save();
        reader.applyScheme();
    }

    /** Ссылка на исходники. */
    private static final String HOMEPAGE = "github.com/Hinduc0der/mdreader-j2me";

    private void showAbout() {
        Form f = new Form("MD Reader");
        f.append(Strings.ABOUT_DESC + version() + "\n\n");
        f.append(Strings.ABOUT_CREDITS);
        if (HOMEPAGE.length() > 0) {
            f.append(Strings.ABOUT_SOURCE + HOMEPAGE + "\n\n");
        }
        f.append(Strings.ABOUT_KEYS);
        f.addCommand(cmdBack);
        f.setCommandListener(this);
        display.setCurrent(f);
    }

    /** Версию берём из манифеста, чтобы не забывать править её в двух местах. */
    private String version() {
        String v = getAppProperty("MIDlet-Version");
        return v == null ? "?" : v;
    }

    // ------------------------------------------------------------------ команды

    public void commandAction(Command c, Displayable d) {
        if (d == menu && c == List.SELECT_COMMAND) {
            switch (menu.getSelectedIndex()) {
                case 0:
                    display.setCurrent(reader);
                    break;
                case 1:
                    showToc();
                    break;
                case 2:
                    showGoto();
                    break;
                case 3:
                    reader.gotoOffset(0);
                    display.setCurrent(reader);
                    break;
                case 4:
                    showSettings();
                    break;
                case 5:
                    display.setCurrent(reader);
                    reader.startAutoScroll();
                    break;
                case 6:
                    showAbout();
                    break;
                default:
                    exit();
            }
            return;
        }
        if (d == toc && c == List.SELECT_COMMAND) {
            reader.gotoOffset(reader.book().chapters[toc.getSelectedIndex()]);
            display.setCurrent(reader);
            return;
        }
        if (d == gotoBox && c == cmdOk) {
            try {
                int pct = Integer.parseInt(gotoBox.getString().trim());
                if (pct < 0) {
                    pct = 0;
                }
                if (pct > 100) {
                    pct = 100;
                }
                reader.gotoPercent(pct);
            } catch (NumberFormatException e) {
                // ввели ерунду — просто возвращаемся
            }
            display.setCurrent(reader);
            return;
        }
        if (d == settingsForm && c == cmdOk) {
            applySettings();
            display.setCurrent(reader);
            return;
        }
        if (c == cmdBack) {
            display.setCurrent(reader);
        }
    }
}
