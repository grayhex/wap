package mdreader;

import java.io.DataInputStream;
import java.io.InputStream;
import java.io.IOException;

/** A single book, with 32 short paragraphs per independently compressed JAR entry. */
public final class Book {
    private String title;
    private int count;
    public final int[] chapters;
    public final String[] names;
    private int current = -1;
    private final String[] window = new String[32];

    public Book() throws IOException {
        DataInputStream in = resource("info");
        try {
            title = readString(in);
            count = in.readInt();
            int n = in.readUnsignedShort();
            chapters = new int[n];
            names = new String[n];
            for (int i = 0; i < n; i++) {
                chapters[i] = in.readInt();
                names[i] = readString(in);
            }
        } finally {
            in.close();
        }
    }

    private DataInputStream resource(String name) throws IOException {
        InputStream stream = getClass().getResourceAsStream("/book/" + name);
        if (stream == null) throw new IOException("Missing book data");
        return new DataInputStream(stream);
    }

    private static String readString(DataInputStream in) throws IOException {
        char[] text = new char[in.readUnsignedShort()];
        for (int i = 0; i < text.length; i++) text[i] = in.readChar();
        return new String(text);
    }

    public String lineAt(long index) throws IOException {
        int block = (int) index / window.length;
        if (block != current) {
            DataInputStream in = resource(String.valueOf(block));
            current = -1;
            try {
                int n = in.readUnsignedByte();
                for (int i = 0; i < n; i++) window[i] = readString(in);
                current = block;
            } finally {
                in.close();
            }
        }
        return window[(int) index % window.length];
    }

    public long size() { return count; }
    public String name() { return title; }
    public int percent(long pos) { return (int) (pos * 100 / (count - 1)); }
    public boolean isHeading(long pos) {
        for (int i = 0; i < chapters.length && chapters[i] <= pos; i++)
            if (chapters[i] == pos) return true;
        return false;
    }
}
