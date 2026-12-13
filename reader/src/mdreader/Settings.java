package mdreader;

import java.io.*;
import javax.microedition.rms.RecordStore;

/** Each MIDlet suite has its own private record store. */
final class Settings {
    int fontSize = 1, scheme, scrollDelay = 900, skip;
    long position;
    boolean fullScreen = true, showStatus = true;

    static Settings load() {
        Settings s = new Settings();
        RecordStore rs = null;
        try {
            rs = RecordStore.openRecordStore("reader", false);
            DataInputStream in = new DataInputStream(new ByteArrayInputStream(rs.getRecord(1)));
            s.position = in.readLong();
            s.skip = in.readUnsignedShort();
            s.fontSize = in.readByte();
            s.scheme = in.readByte();
            s.scrollDelay = in.readInt();
            s.fullScreen = in.readBoolean();
            s.showStatus = in.readBoolean();
        } catch (Exception e) {
            return new Settings();
        } finally {
            close(rs);
        }
        return s;
    }

    void save() {
        RecordStore rs = null;
        try {
            ByteArrayOutputStream buffer = new ByteArrayOutputStream();
            DataOutputStream out = new DataOutputStream(buffer);
            out.writeLong(position);
            out.writeShort(skip);
            out.writeByte(fontSize);
            out.writeByte(scheme);
            out.writeInt(scrollDelay);
            out.writeBoolean(fullScreen);
            out.writeBoolean(showStatus);
            byte[] data = buffer.toByteArray();
            rs = RecordStore.openRecordStore("reader", true);
            if (rs.getNumRecords() == 0) rs.addRecord(data, 0, data.length);
            else rs.setRecord(1, data, 0, data.length);
        } catch (Exception e) {
            // Reading is still possible when RMS is full.
        } finally {
            close(rs);
        }
    }

    private static void close(RecordStore rs) {
        try {
            if (rs != null) rs.closeRecordStore();
        } catch (Exception ignored) {}
    }
}
