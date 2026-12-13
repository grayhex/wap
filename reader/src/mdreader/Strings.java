package mdreader;

final class Strings {

    private Strings() {
    }

    // Команды
    static final String BACK = "Назад";
    static final String EXIT = "Выход";
    static final String OK = "OK";

    // Чтение
    static final String NO_BOOK = "Книга не открыта";
    static final String READ_ERROR = "Ошибка чтения";
    static final String END = "Конец";
    static final String START = "Начало";
    static final String NO_HEADING_FWD = "Заголовков дальше нет";
    static final String NO_HEADING_BACK = "Заголовков выше нет";
    static final String AUTOSCROLL_ON = "Автопрокрутка вкл";
    static final String AUTOSCROLL_OFF = "Автопрокрутка выкл";
    static final String SPEED = "Скорость: ";
    static final String MS = " мс";
    static final String FONT_IS = "Шрифт: ";
    static final String FONT_SMALL_LC = "мелкий";
    static final String FONT_MEDIUM_LC = "средний";
    static final String FONT_LARGE_LC = "крупный";

    // Меню
    static final String MENU = "Меню";
    static final String RESUME = "Продолжить чтение";
    static final String CONTENTS = "Содержание";
    static final String GOTO_PERCENT = "Перейти к %";
    static final String SETTINGS = "Настройки";
    static final String AUTOSCROLL = "Автопрокрутка";
    static final String ABOUT = "О программе";
    static final String GOTO_TITLE = "Перейти к % (0-100)";

    // Настройки
    static final String FONT = "Шрифт";
    static final String[] FONT_SIZES = { "Мелкий", "Средний", "Крупный" };
    static final String THEME = "Тема";
    static final String[] THEMES = { "День", "Ночь", "Сепия" };
    static final String VIEW = "Вид";
    static final String[] VIEW_OPTIONS = { "Во весь экран", "Строка состояния" };

    // Ошибки
    static final String ERROR = "Ошибка";

    // О программе
    static final String ABOUT_DESC = "GPRS club · MD Reader для Java ME.\nВерсия ";
    static final String ABOUT_CREDITS = "Замысел и постановка задачи: hinducoder\nКод: Claude (Anthropic)\n\n";
    static final String ABOUT_SOURCE = "Исходники:\n";
    static final String ABOUT_KEYS =
        "2 / 8 — строка\n7 / 9 — страница\n4 / 6 — глава\n5 / Enter — меню\nПробел / Backspace — вперёд / назад\n"
        + "0 — автопрокрутка\n1 / 3 — скорость\n* — тема\n# — шрифт\n";
}
