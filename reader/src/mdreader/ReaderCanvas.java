package mdreader;

import java.io.IOException;
import java.util.Timer;
import java.util.TimerTask;

import javax.microedition.lcdui.Canvas;
import javax.microedition.lcdui.Font;
import javax.microedition.lcdui.Graphics;

/**
 * Экран чтения: сам считает разметку, сам рисует, сам листает.
 * Страница задаётся парой (номер абзаца, номер визуальной строки внутри неё).
 */
public class ReaderCanvas extends Canvas {

    private final MDReaderMIDlet midlet;
    private final Settings st;
    private Book book;

    private long pageOff;
    private int pageSkip;

    private long nextOff;
    private int nextSkip;

    private Timer scrollTimer;
    private boolean autoScroll;

    private String toast;
    private long toastUntil;

    // цвета текущей схемы
    private int cBg;
    private int cFg;
    private int cDim;
    private int cAccent;

    public ReaderCanvas(MDReaderMIDlet midlet, Settings st) {
        this.midlet = midlet;
        this.st = st;
        setFullScreenMode(st.fullScreen);
        applyScheme();
    }

    public void setBook(Book b, long off, int skip) {
        this.book = b;
        this.pageOff = off < 0 || off >= b.size() ? 0 : off;
        this.pageSkip = skip;
        repaint();
    }

    public Book book() {
        return book;
    }

    public int skip() { return pageSkip; }

    public long position() {
        return pageOff;
    }

    public void applyScheme() {
        switch (st.scheme) {
            case 1: // ночь
                cBg = 0x000000;
                cFg = 0xD8D8D8;
                cDim = 0x707070;
                cAccent = 0x8FB8E8;
                break;
            case 2: // сепия
                cBg = 0xF3E7CE;
                cFg = 0x3B2F20;
                cDim = 0x8A7A5C;
                cAccent = 0x7A4B1E;
                break;
            default: // день
                cBg = 0xFFFFFF;
                cFg = 0x101010;
                cDim = 0x909090;
                cAccent = 0x1A4E8A;
        }
        setFullScreenMode(st.fullScreen);
        repaint();
    }

    // ------------------------------------------------------------------ шрифты

    private int baseSize() {
        if (st.fontSize <= 0) {
            return Font.SIZE_SMALL;
        }
        return st.fontSize == 1 ? Font.SIZE_MEDIUM : Font.SIZE_LARGE;
    }

    private Font fontFor(long line) {
        return Font.getFont(Font.FACE_PROPORTIONAL,
            book.isHeading(line) ? Font.STYLE_BOLD : Font.STYLE_PLAIN, baseSize());
    }

    /**
     * Ширина колонки текста. На широком экране (внутренний дисплей E90 — 800 точек)
     * строка во всю ширину нечитаема, поэтому колонку ограничиваем примерно
     * 45 знаками и центрируем.
     */
    private int columnWidth() {
        int w = getWidth() - 4;
        Font f = Font.getFont(Font.FACE_PROPORTIONAL, Font.STYLE_PLAIN, baseSize());
        int max = f.charWidth('о') * 45;
        return w > max ? max : w;
    }

    private int marginX() {
        return (getWidth() - columnWidth()) / 2;
    }

    // ------------------------------------------------------------------ разметка

    /** Границы визуальных строк блока: пары (начало, конец) в тексте блока. */
    private int[] wrap(String t, Font font) {
        int avail = columnWidth() - 4;
        int n = t.length();
        if (n == 0) {
            return new int[] { 0, 0 };
        }
        int[] res = new int[16];
        int cnt = 0;
        int start = 0;
        int lastSpace = -1;
        int w = 0;

        for (int i = 0; i < n; i++) {
            char c = t.charAt(i);
            int cw = font.charWidth(c);
            if (c == ' ') {
                lastSpace = i;
            }
            if (w + cw > avail && i > start) {
                int brk = (lastSpace > start) ? lastSpace : i;
                if (cnt + 2 > res.length) {
                    int[] bigger = new int[res.length * 2];
                    System.arraycopy(res, 0, bigger, 0, cnt);
                    res = bigger;
                }
                res[cnt++] = start;
                res[cnt++] = brk;
                start = (lastSpace > start) ? brk + 1 : brk;
                lastSpace = -1;
                w = 0;
                for (int k = start; k <= i; k++) {
                    w += font.charWidth(t.charAt(k));
                }
            } else {
                w += cw;
            }
        }
        if (cnt + 2 > res.length) {
            int[] bigger = new int[res.length + 2];
            System.arraycopy(res, 0, bigger, 0, cnt);
            res = bigger;
        }
        res[cnt++] = start;
        res[cnt++] = n;

        int[] out = new int[cnt];
        System.arraycopy(res, 0, out, 0, cnt);
        return out;
    }

    private int wrapCount(long line) throws IOException {
        return wrap(book.lineAt(line), fontFor(line)).length / 2;
    }

    // ------------------------------------------------------------------ рисование

    protected void paint(Graphics g) {
        int w = getWidth();
        int h = getHeight();
        g.setColor(cBg);
        g.fillRect(0, 0, w, h);

        if (book == null) {
            g.setColor(cFg);
            g.setFont(Font.getFont(Font.FACE_PROPORTIONAL, Font.STYLE_PLAIN, Font.SIZE_MEDIUM));
            g.drawString(Strings.NO_BOOK, 4, 4, Graphics.TOP | Graphics.LEFT);
            return;
        }

        int statusH = st.showStatus ? Font.getFont(Font.FACE_PROPORTIONAL, Font.STYLE_PLAIN, Font.SIZE_SMALL).getHeight() + 2 : 0;
        try {
            layout(g, pageOff, pageSkip, h - statusH, true);
        } catch (IOException e) {
            g.setColor(cFg);
            g.drawString(Strings.READ_ERROR, 4, 4, Graphics.TOP | Graphics.LEFT);
        }

        if (statusH > 0) {
            drawStatus(g, w, h, statusH);
        }
        if (toast != null && System.currentTimeMillis() < toastUntil) {
            drawToast(g, w, h);
        }
    }

    /**
     * Общий проход разметки: рисует (draw=true) или только считает, где кончится страница.
     * Результат попадает в nextOff/nextSkip.
     */
    private void layout(Graphics g, long startOff, int skip, int bottom, boolean draw) throws IOException {
        int x = marginX() + 2;
        int y = 2;
        for (long off = startOff; off < book.size(); off++) {
            String text = book.lineAt(off);
            Font font = fontFor(off);
            int lh = font.getHeight();
            int[] parts = wrap(text, font);
            if (skip >= parts.length / 2) skip = 0;
            for (int k = skip; k < parts.length / 2; k++) {
                if (y + lh > bottom && y > 2) {
                    nextOff = off;
                    nextSkip = k;
                    return;
                }
                if (draw && text.length() > 0) {
                    g.setFont(font);
                    g.setColor(book.isHeading(off) ? cAccent : cFg);
                    int start = parts[k * 2];
                    g.drawSubstring(text, start, parts[k * 2 + 1] - start, x, y, Graphics.TOP | Graphics.LEFT);
                }
                y += text.length() == 0 ? lh / 2 : lh;
            }
            skip = 0;
        }
        nextOff = book.size();
        nextSkip = 0;
    }

    private void drawStatus(Graphics g, int w, int h, int statusH) {
        Font f = Font.getFont(Font.FACE_PROPORTIONAL, Font.STYLE_PLAIN, Font.SIZE_SMALL);
        g.setFont(f);
        int y = h - statusH + 1;
        g.setColor(cBg);
        g.fillRect(0, h - statusH, w, statusH);
        g.setColor(cDim);
        g.drawLine(0, h - statusH, w, h - statusH);

        String left = book.name();
        String right = book.percent(pageOff) + "%";

        // Значок автопрокрутки рисуем треугольником, а не символом: в шрифтах S60 и S40
        // нет U+25B6, и телефон вместо стрелки ставит пустой квадрат (проверено на E90).
        int triW = autoScroll ? Math.max(4, f.getHeight() / 2) : 0;
        int triGap = autoScroll ? 3 : 0;
        int rw = f.stringWidth(right) + triW + triGap;
        while (left.length() > 3 && f.stringWidth(left) > w - rw - 8) {
            left = left.substring(0, left.length() - 2);
        }
        g.drawString(left, 2, y, Graphics.TOP | Graphics.LEFT);
        g.drawString(right, w - 2 - triW - triGap, y, Graphics.TOP | Graphics.RIGHT);
        if (autoScroll) {
            int tx = w - 2 - triW;
            int ty = y + (f.getHeight() - triW) / 2;
            g.fillTriangle(tx, ty, tx, ty + triW, tx + triW, ty + triW / 2);
        }
    }

    private void drawToast(Graphics g, int w, int h) {
        Font f = Font.getFont(Font.FACE_PROPORTIONAL, Font.STYLE_BOLD, Font.SIZE_SMALL);
        g.setFont(f);
        int tw = f.stringWidth(toast) + 10;
        int th = f.getHeight() + 6;
        int x = (w - tw) / 2;
        int y = h / 2 - th / 2;
        g.setColor(cFg);
        g.fillRect(x, y, tw, th);
        g.setColor(cBg);
        g.drawString(toast, x + 5, y + 3, Graphics.TOP | Graphics.LEFT);
    }

    public void toast(String msg) {
        toast = msg;
        toastUntil = System.currentTimeMillis() + 1200;
        repaint();
    }

    // ------------------------------------------------------------------ навигация

    private int textBottom() {
        int statusH = st.showStatus ? Font.getFont(Font.FACE_PROPORTIONAL, Font.STYLE_PLAIN, Font.SIZE_SMALL).getHeight() + 2 : 0;
        return getHeight() - statusH;
    }

    public void pageDown() {
        try {
            layout(null, pageOff, pageSkip, textBottom(), false);
            if (nextOff >= book.size() && nextSkip == 0) {
                toast(Strings.END);
                return;
            }
            pageOff = nextOff;
            pageSkip = nextSkip;
            repaint();
        } catch (IOException e) {
            toast(Strings.READ_ERROR);
        }
    }

    public void pageUp() {
        try {
            int remaining = textBottom() - 2;
            while (remaining > 0) {
                long savedOffset = pageOff;
                int savedSkip = pageSkip;
                if (!lineUp()) break;
                int height = fontFor(pageOff).getHeight();
                if (book.lineAt(pageOff).length() == 0) height /= 2;
                if (height > remaining) {
                    pageOff = savedOffset;
                    pageSkip = savedSkip;
                    break;
                }
                remaining -= height;
            }
            repaint();
        } catch (IOException e) {
            toast(Strings.READ_ERROR);
        }
    }

    public void lineDown() {
        try {
            if (pageSkip + 1 < wrapCount(pageOff)) {
                pageSkip++;
            } else if (pageOff + 1 < book.size()) {
                pageOff++;
                pageSkip = 0;
            } else {
                stopAutoScroll();
                toast(Strings.END);
            }
            repaint();
        } catch (IOException e) {
            toast(Strings.READ_ERROR);
        }
    }

    private boolean lineUp() throws IOException {
        if (pageSkip > 0) {
            pageSkip--;
        } else if (pageOff > 0) {
            pageSkip = wrapCount(--pageOff) - 1;
        } else return false;
        return true;
    }

    public void lineUpPublic() {
        try {
            if (!lineUp()) {
                toast(Strings.START);
            }
            repaint();
        } catch (IOException e) {
            toast(Strings.READ_ERROR);
        }
    }

    /** Следующий/предыдущий заголовок — «глава». */
    private void jumpHeading(boolean forward) {
        int n = book.chapters.length;
        for (int j = 0; j < n; j++) {
            int off = book.chapters[forward ? j : n - 1 - j];
            if (forward ? off > pageOff : off < pageOff) {
                gotoOffset(off);
                return;
            }
        }
        toast(forward ? Strings.NO_HEADING_FWD : Strings.NO_HEADING_BACK);
    }

    public void gotoOffset(long off) {
        pageOff = off;
        pageSkip = 0;
        repaint();
    }

    public void gotoPercent(int pct) {
        gotoOffset((book.size() - 1) * pct / 100);
    }

    // ------------------------------------------------------------------ автопрокрутка

    public void toggleAutoScroll() {
        if (autoScroll) {
            stopAutoScroll();
            toast(Strings.AUTOSCROLL_OFF);
        } else {
            startAutoScroll();
            toast(Strings.AUTOSCROLL_ON);
        }
    }

    public void startAutoScroll() {
        stopAutoScroll();
        autoScroll = true;
        scrollTimer = new Timer();
        scrollTimer.schedule(new TimerTask() {
            public void run() {
                midlet.scroll();
            }
        }, st.scrollDelay, st.scrollDelay);
    }

    public void stopAutoScroll() {
        autoScroll = false;
        if (scrollTimer != null) {
            scrollTimer.cancel();
            scrollTimer = null;
        }
    }

    public boolean isAutoScroll() {
        return autoScroll;
    }

    public void changeSpeed(int delta) {
        st.scrollDelay += delta;
        if (st.scrollDelay < 200) {
            st.scrollDelay = 200;
        }
        if (st.scrollDelay > 4000) {
            st.scrollDelay = 4000;
        }
        if (autoScroll) {
            startAutoScroll();
        }
        toast(Strings.SPEED + st.scrollDelay + Strings.MS);
    }

    // ------------------------------------------------------------------ клавиши

    protected void keyPressed(int key) {
        int action = -1;
        try {
            action = getGameAction(key);
        } catch (Exception e) {
            // на части аппаратов getGameAction кидается на странных кодах
        }

        if (key >= KEY_NUM0 && key <= KEY_NUM9) action = -1;
        if (key == Canvas.KEY_NUM5 || key == 10 || key == 13 || action == Canvas.FIRE) {
            midlet.showMenu();
            return;
        }
        if (key == Canvas.KEY_NUM2 || action == Canvas.UP) {
            lineUpPublic();
            return;
        }
        if (key == Canvas.KEY_NUM8 || action == Canvas.DOWN) {
            lineDown();
            return;
        }
        if (key == Canvas.KEY_NUM4 || action == Canvas.LEFT) {
            jumpHeading(false);
            return;
        }
        if (key == Canvas.KEY_NUM6 || action == Canvas.RIGHT) {
            jumpHeading(true);
            return;
        }
        if (key == Canvas.KEY_NUM7 || action == Canvas.GAME_A) {
            pageUp();
            return;
        }
        if (key == Canvas.KEY_NUM9 || action == Canvas.GAME_B) {
            pageDown();
            return;
        }
        if (key == ' ') {
            pageDown();
            return;
        }
        if (key == 8) {
            pageUp();
            return;
        }
        if (key == Canvas.KEY_NUM0) {
            toggleAutoScroll();
            return;
        }
        if (key == Canvas.KEY_NUM1) {
            changeSpeed(150);
            return;
        }
        if (key == Canvas.KEY_NUM3) {
            changeSpeed(-150);
            return;
        }
        if (key == Canvas.KEY_STAR) {
            st.scheme = (st.scheme + 1) % 3;
            applyScheme();
            return;
        }
        if (key == Canvas.KEY_POUND) {
            pageSkip = 0;
            st.fontSize = (st.fontSize + 1) % 3;
            applyScheme();
            toast(Strings.FONT_IS + (st.fontSize == 0 ? Strings.FONT_SMALL_LC
                : st.fontSize == 1 ? Strings.FONT_MEDIUM_LC : Strings.FONT_LARGE_LC));
            return;
        }
        // левая/правая софт-клавиши на S40 и SE
        if (key == -6 || key == -21) {
            midlet.showMenu();
            return;
        }
        if (key == -7 || key == -22) {
            midlet.exit();
            return;
        }
    }

    protected void keyRepeated(int key) {
        keyPressed(key);
    }

    /** Листание тапом по экрану — для сенсорных аппаратов вроде 5800 и китайских. */
    protected void pointerPressed(int x, int y) {
        if (y < getHeight() / 3) {
            pageUp();
        } else if (y > getHeight() * 2 / 3) {
            pageDown();
        } else {
            midlet.showMenu();
        }
    }
}
