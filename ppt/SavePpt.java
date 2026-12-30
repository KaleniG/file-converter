import java.awt.Color;
import java.awt.geom.AffineTransform;
import java.awt.geom.Path2D;
import java.awt.geom.Rectangle2D;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.Set;
import javax.imageio.ImageIO;
import org.apache.poi.ddf.EscherPropertyTypes;
import org.apache.poi.hslf.usermodel.*;
import org.apache.poi.sl.draw.DrawPaint;
import org.apache.poi.sl.usermodel.LineDecoration;
import org.apache.poi.sl.usermodel.PaintStyle;
import org.apache.poi.sl.usermodel.PictureData.PictureType;
import org.apache.poi.sl.usermodel.ShapeType;
import org.apache.poi.sl.usermodel.StrokeStyle;
import org.apache.poi.sl.usermodel.TableCell.BorderEdge;
import org.apache.poi.sl.usermodel.TextParagraph.TextAlign;
import org.apache.poi.sl.usermodel.TextShape.TextDirection;
import org.apache.poi.sl.usermodel.VerticalAlignment;
import org.apache.poi.xslf.usermodel.*;
import org.openxmlformats.schemas.drawingml.x2006.main.CTFontReference;
import org.openxmlformats.schemas.presentationml.x2006.main.CTShape;

/**
 * Saves a presentation in PowerPoint's format from before 2007, with Apache POI.
 *
 *   java SavePpt FILE.pptx NEW-FILE.ppt FOLDER
 *
 * Text, pictures, simple shapes and tables stay what they are. Everything else is
 * cut out of pictures of the slides, which are in the folder: slide-N.png, and
 * ground-N.png with only what comes from the master.
 */
public class SavePpt {
    static final Set<PictureType> KNOWN = Set.of(PictureType.PNG, PictureType.JPEG, PictureType.EMF, PictureType.WMF);

    static final int PLAIN = 0, PICTURE = 3; // kinds of areas, which HSLFFill keeps to itself
    static final int NEWEST_SHAPE = 202; // that the old format knows
    static final Map<Character, Character> DINGBATS = Map.of('l', '\u25cf', 'n', '\u25a0', 'q', '\u2751', 'u', '\u25c6', 'v', '\u2756',
        '\u00a7', '\u25aa', '\u00d8', '\u27a2', '\u00e0', '\u2192', '\u00fc', '\u2713');

    final HSLFSlideShow made = new HSLFSlideShow();
    final double width, height;
    HSLFSlide slide;
    BufferedImage whole;

    SavePpt(XMLSlideShow source, File folder) throws IOException {
        made.setPageSize(source.getPageSize());
        width = source.getPageSize().getWidth();
        height = source.getPageSize().getHeight();
        int number = 0;
        for (XSLFSlide from : source.getSlides()) {
            number++;
            slide = made.createSlide();
            slide.setHidden(from.isHidden());
            whole = read(new File(folder, "slide-" + number + ".png"));
            ground(new File(folder, "ground-" + number + ".png"));
            for (XSLFShape shape : from.getShapes()) add(shape, new AffineTransform());
        }
    }

    static BufferedImage read(File file) throws IOException {
        return file.exists() ? ImageIO.read(file) : null;
    }

    /** What is behind everything: a color, or a picture. */
    void ground(File file) throws IOException {
        BufferedImage image = read(file);
        if (image == null) return;
        slide.setFollowMasterBackground(false);
        HSLFFill fill = slide.getBackground().getFill();
        Color color = onlyColor(image);
        if (color != null) {
            fill.setFillType(PLAIN);
            fill.setForegroundColor(color);
        } else {
            fill.setFillType(PICTURE);
            fill.setPictureData(picture(image, true));
        }
    }

    static Color onlyColor(BufferedImage image) {
        int first = image.getRGB(0, 0);
        for (int y = 0; y < image.getHeight(); y += 2)
            for (int x = 0; x < image.getWidth(); x += 2)
                if (image.getRGB(x, y) != first) return null;
        return new Color(first);
    }

    /** As the smaller one of PNG, and JPEG for photos. */
    HSLFPictureData picture(BufferedImage image, boolean opaque) throws IOException {
        ByteArrayOutputStream png = new ByteArrayOutputStream(), jpeg = new ByteArrayOutputStream();
        ImageIO.write(image, "png", png);
        if (opaque && png.size() > 300_000) {
            BufferedImage plain = new BufferedImage(image.getWidth(), image.getHeight(), BufferedImage.TYPE_INT_RGB);
            plain.getGraphics().drawImage(image, 0, 0, Color.WHITE, null);
            ImageIO.write(plain, "jpeg", jpeg);
        }
        boolean photo = jpeg.size() > 0 && jpeg.size() < png.size() / 2;
        return made.addPicture((photo ? jpeg : png).toByteArray(), photo ? PictureType.JPEG : PictureType.PNG);
    }

    void add(XSLFShape shape, AffineTransform outer) {
        try {
            if (shape instanceof XSLFGroupShape group) {
                Rectangle2D inside = group.getInteriorAnchor(), outside = group.getAnchor();
                AffineTransform inner = new AffineTransform(outer);
                inner.translate(outside.getX(), outside.getY());
                inner.scale(inside.getWidth() == 0 ? 1 : outside.getWidth() / inside.getWidth(),
                            inside.getHeight() == 0 ? 1 : outside.getHeight() / inside.getHeight());
                inner.translate(-inside.getX(), -inside.getY());
                if (group.getRotation() != 0 || group.getFlipHorizontal() || group.getFlipVertical()) cut(group, outer);
                else for (XSLFShape part : group.getShapes()) add(part, inner);
            } else if (shape instanceof XSLFPictureShape picture) {
                if (!add(picture, outer)) cut(shape, outer);
            } else if (shape instanceof XSLFTable table) {
                if (!add(table, outer)) cut(shape, outer);
            } else if (shape instanceof XSLFConnectorShape line) {
                add(line, outer);
            } else if (shape instanceof XSLFTextShape text) {
                add(text, outer);
            } else {
                cut(shape, outer); // charts, diagrams and the like
            }
        } catch (RuntimeException | IOException error) {
            try {
                cut(shape, outer);
            } catch (RuntimeException | IOException again) {
                System.err.println("Left out: " + shape.getShapeName());
            }
        }
    }

    static Rectangle2D place(Rectangle2D anchor, AffineTransform outer) {
        return outer.createTransformedShape(anchor).getBounds2D();
    }

    /** A piece of the picture of the slide. */
    void cut(XSLFShape shape, AffineTransform outer) throws IOException {
        Rectangle2D anchor = shape.getAnchor();
        if (whole == null || anchor == null) return;
        Rectangle2D place = place(anchor, outer).createIntersection(new Rectangle2D.Double(0, 0, width, height));
        double scale = whole.getWidth() / width;
        int x = (int) (place.getX() * scale), y = (int) (place.getY() * scale);
        int wide = Math.min((int) Math.ceil(place.getWidth() * scale), whole.getWidth() - x);
        int high = Math.min((int) Math.ceil(place.getHeight() * scale), whole.getHeight() - y);
        if (wide < 2 || high < 2) return;
        HSLFPictureShape made = slide.createPicture(picture(whole.getSubimage(x, y, wide, high), true));
        made.setAnchor(new Rectangle2D.Double(x / scale, y / scale, wide / scale, high / scale));
    }

    boolean add(XSLFPictureShape from, AffineTransform outer) throws IOException {
        XSLFPictureData data = from.getPictureData();
        if (data == null) return false;
        HSLFPictureData copy;
        if (KNOWN.contains(data.getType())) {
            copy = made.addPicture(data.getData(), data.getType());
        } else {
            BufferedImage image = null;
            try {
                image = ImageIO.read(data.getInputStream());
            } catch (IOException | RuntimeException error) {
                // cut out instead
            }
            if (image == null) return false;
            copy = picture(image, false);
        }
        HSLFPictureShape picture = slide.createPicture(copy);
        picture.setAnchor(place(from.getAnchor(), outer));
        picture.setRotation(from.getRotation());
        if (from.getFlipHorizontal()) picture.setFlipHorizontal(true);
        if (from.getFlipVertical()) picture.setFlipVertical(true);
        java.awt.Insets cropped = from.getClipping(); // in thousandths of a percent
        if (cropped != null) {
            picture.setEscherProperty(EscherPropertyTypes.BLIP__CROPFROMTOP, part(cropped.top));
            picture.setEscherProperty(EscherPropertyTypes.BLIP__CROPFROMBOTTOM, part(cropped.bottom));
            picture.setEscherProperty(EscherPropertyTypes.BLIP__CROPFROMLEFT, part(cropped.left));
            picture.setEscherProperty(EscherPropertyTypes.BLIP__CROPFROMRIGHT, part(cropped.right));
        }
        line(from, picture);
        return true;
    }

    static int part(int thousandths) {
        return (int) (thousandths / 100_000.0 * 65536);
    }

    void add(XSLFConnectorShape from, AffineTransform outer) {
        ShapeType type = from.getShapeType();
        HSLFSimpleShape line = type == null || !known(type) || type == ShapeType.LINE || type == ShapeType.STRAIGHT_CONNECTOR_1
            ? new HSLFLine() : new HSLFAutoShape(type);
        line.setAnchor(place(from.getAnchor(), outer));
        line.setRotation(from.getRotation());
        line.setFlipHorizontal(from.getFlipHorizontal());
        line.setFlipVertical(from.getFlipVertical());
        slide.addShape(line);
        line(from, line);
    }

    static boolean known(ShapeType type) {
        return type.nativeId > 0 && type.nativeId <= NEWEST_SHAPE;
    }

    static void line(XSLFSimpleShape from, HSLFSimpleShape to) {
        Color color = from.getLineColor();
        if (color == null && !(from instanceof XSLFConnectorShape)) {
            to.setLineColor(null);
            return;
        }
        to.setLineColor(color == null ? Color.BLACK : color);
        to.setLineWidth(from.getLineWidth() > 0 ? from.getLineWidth() : 0.75);
        StrokeStyle.LineDash dash = from.getLineDash();
        if (dash != null && dash != StrokeStyle.LineDash.SOLID) to.setLineDash(dash);
        LineDecoration.DecorationShape head = from.getLineHeadDecoration(), tail = from.getLineTailDecoration();
        if (head != null && head != LineDecoration.DecorationShape.NONE) to.setLineHeadDecoration(head);
        if (tail != null && tail != LineDecoration.DecorationShape.NONE) to.setLineTailDecoration(tail);
    }

    /** The color of an area, or the middle one of a gradient. null without one. */
    static Color fill(PaintStyle paint) {
        if (paint instanceof PaintStyle.SolidPaint solid) return DrawPaint.applyColorTransform(solid.getSolidColor());
        if (paint instanceof PaintStyle.GradientPaint gradient) {
            int red = 0, green = 0, blue = 0, count = 0;
            for (var stop : gradient.getGradientColors()) {
                Color color = DrawPaint.applyColorTransform(stop);
                red += color.getRed();
                green += color.getGreen();
                blue += color.getBlue();
                count++;
            }
            if (count > 0) return new Color(red / count, green / count, blue / count);
        }
        return null;
    }

    void add(XSLFTextShape from, AffineTransform outer) throws IOException {
        boolean silent = from.getText().isBlank();
        PaintStyle paint = from.getFillStyle().getPaint();
        if (silent && from.isPlaceholder() && paint == null) return;
        if (paint instanceof PaintStyle.TexturePaint) { // a picture in a shape
            cut(from, outer);
            return;
        }
        HSLFTextShape to;
        ShapeType type = from.getShapeType();
        if (from instanceof XSLFFreeformShape free) {
            HSLFFreeformShape shape = new HSLFFreeformShape();
            Path2D path = free.getPath();
            path.transform(outer);
            shape.setPath(path);
            to = shape;
        } else if (type == null || type == ShapeType.RECT) {
            to = from.getLineColor() == null && paint == null ? new HSLFTextBox() : new HSLFAutoShape(ShapeType.RECT);
            to.setAnchor(place(from.getAnchor(), outer));
        } else if (!known(type)) {
            cut(from, outer);
            return;
        } else {
            to = new HSLFAutoShape(type);
            to.setAnchor(place(from.getAnchor(), outer));
        }
        Color color = fill(paint);
        slide.addShape(to);
        to.setFillColor(color);
        if (color != null && color.getAlpha() < 255) to.getFill().setForegroundColor(color);
        line(from, to);
        to.setRotation(from.getRotation());
        if (from.getFlipHorizontal()) to.setFlipHorizontal(true);
        if (from.getFlipVertical()) to.setFlipVertical(true);
        if (silent) return;
        to.setLeftInset(from.getLeftInset());
        to.setRightInset(from.getRightInset());
        to.setTopInset(from.getTopInset());
        to.setBottomInset(from.getBottomInset());
        to.setWordWrap(from.getWordWrap());
        to.setVerticalAlignment(from.getVerticalAlignment() == null ? VerticalAlignment.TOP : from.getVerticalAlignment());
        if (from.getTextDirection() != null && from.getTextDirection() != TextDirection.HORIZONTAL) to.setTextDirection(from.getTextDirection());
        text(from.getTextParagraphs(), to);
    }

    static void text(List<XSLFTextParagraph> paragraphs, HSLFTextShape to) {
        boolean first = true;
        int[] numbers = new int[10];
        for (XSLFTextParagraph from : paragraphs) {
            boolean begins = true;
            int level = Math.max(0, Math.min(from.getIndentLevel(), 9));
            for (int deeper = level + 1; deeper < numbers.length; deeper++) numbers[deeper] = 0;
            if (from.getText().isBlank()) {
                HSLFTextRun run = first ? to.setText(" ") : to.appendText(" ", true);
                Double size = from.getTextRuns().isEmpty() ? from.getDefaultFontSize() : from.getTextRuns().get(0).getFontSize();
                if (size != null && size > 0) run.setFontSize(size);
                run.getTextParagraph().setBullet(false);
                first = false;
                continue;
            }
            String number = "";
            if (from.getAutoNumberingScheme() != null) {
                Integer start = from.getAutoNumberingStartAt();
                numbers[level] = numbers[level] == 0 ? (start == null ? 1 : start) : numbers[level] + 1;
                number = from.getAutoNumberingScheme().format(numbers[level]) + "\t";
            } else {
                numbers[level] = 0;
            }
            for (XSLFTextRun source : from.getTextRuns()) {
                String words = number + source.getRawText().replace('\n', '\u000b');
                if (words.isEmpty()) continue;
                HSLFTextRun run = first ? to.setText(words) : to.appendText(words, begins);
                look(source, run);
                if (begins) paragraph(from, run.getTextParagraph());
                first = begins = false;
                number = "";
            }
        }
    }

    static void look(XSLFTextRun from, HSLFTextRun to) {
        if (from.getFontFamily() != null) to.setFontFamily(from.getFontFamily());
        if (from.getFontSize() != null) to.setFontSize(from.getFontSize());
        Color color = styled(from);
        if (color == null) color = fill(from.getFontColor());
        to.setFontColor(color == null ? Color.BLACK : color);
        to.setBold(from.isBold());
        to.setItalic(from.isItalic());
        to.setUnderlined(from.isUnderlined());
        to.setStrikethrough(from.isStrikethrough());
        if (from.isSuperscript()) to.setSuperscript(33);
        if (from.isSubscript()) to.setSuperscript(-25);
        XSLFHyperlink link = from.getHyperlink();
        if (link != null && link.getAddress() != null && link.getAddress().matches("(https?|mailto):.*"))
            to.createHyperlink().linkToUrl(link.getAddress());
    }

    /** The color that the style of the shape gives its text, when the text has none of its own. */
    static Color styled(XSLFTextRun run) {
        XSLFTextShape shape = run.getParagraph().getParentShape();
        if (shape.isPlaceholder() || !(shape.getXmlObject() instanceof CTShape known) || known.getStyle() == null) return null;
        if (run.getRPr(false) != null && run.getRPr(false).isSetSolidFill()) return null;
        CTFontReference font = known.getStyle().getFontRef();
        return font == null || !font.isSetSchemeClr() && !font.isSetSrgbClr() ? null
            : new XSLFColor(font, shape.getSheet().getTheme(), null, shape.getSheet()).getColor();
    }

    static void paragraph(XSLFTextParagraph from, HSLFTextParagraph to) {
        TextAlign align = from.getTextAlign();
        to.setTextAlign(align == null ? TextAlign.LEFT : align);
        to.setIndentLevel(Math.min(from.getIndentLevel(), 4));
        Double left = from.getLeftMargin(), indent = from.getIndent();
        // Here the first line has a place of its own, there it is a distance.
        to.setLeftMargin(left == null ? 0.0 : left);
        to.setIndent(Math.max(0, (left == null ? 0.0 : left) + (indent == null ? 0.0 : indent)));
        if (from.getLineSpacing() != null) to.setLineSpacing(from.getLineSpacing());
        if (from.getSpaceBefore() != null) to.setSpaceBefore(from.getSpaceBefore());
        if (from.getSpaceAfter() != null) to.setSpaceAfter(from.getSpaceAfter());
        boolean dotted = from.isBullet() && from.getAutoNumberingScheme() == null;
        to.setBullet(dotted);
        if (dotted) {
            String sign = from.getBulletCharacter();
            to.setBulletChar(sign == null || sign.isEmpty() || sign.charAt(0) >= 0xF000 ? '•' : sign.charAt(0));
            Color color = fill(from.getBulletFontColor());
            if (color != null) to.setBulletColor(color);
        }
    }

    boolean add(XSLFTable from, AffineTransform outer) {
        int rows = from.getNumberOfRows(), columns = from.getNumberOfColumns();
        if (rows * columns == 0 || rows * columns > 400) return false;
        for (XSLFTableRow row : from.getRows())
            for (XSLFTableCell cell : row.getCells())
                if (cell.isMerged() || cell.getGridSpan() > 1 || cell.getRowSpan() > 1) return false;
        HSLFTable to = slide.createTable(rows, columns);
        for (int c = 0; c < columns; c++) to.setColumnWidth(c, from.getColumnWidth(c) * outer.getScaleX());
        for (int r = 0; r < rows; r++) {
            to.setRowHeight(r, from.getRowHeight(r) * outer.getScaleY());
            for (int c = 0; c < columns; c++) {
                XSLFTableCell cell = from.getCell(r, c);
                HSLFTableCell copy = to.getCell(r, c);
                if (cell == null || copy == null) continue;
                copy.setFillColor(fill(cell.getFillStyle().getPaint()));
                for (BorderEdge edge : BorderEdge.values()) {
                    Color color = cell.getBorderColor(edge);
                    Double wide = cell.getBorderWidth(edge);
                    if (color != null) {
                        copy.setBorderColor(edge, color);
                        copy.setBorderWidth(edge, wide == null || wide <= 0 ? 1 : wide);
                    }
                }
                copy.setLeftInset(cell.getLeftInset());
                copy.setRightInset(cell.getRightInset());
                copy.setTopInset(cell.getTopInset());
                copy.setBottomInset(cell.getBottomInset());
                copy.setVerticalAlignment(cell.getVerticalAlignment() == null ? VerticalAlignment.TOP : cell.getVerticalAlignment());
                if (!cell.getText().isBlank()) text(cell.getTextParagraphs(), copy);
            }
        }
        Rectangle2D place = place(from.getAnchor(), outer);
        to.moveTo(place.getX(), place.getY());
        return true;
    }

    public static void main(String[] arguments) throws IOException {
        System.setProperty("java.awt.headless", "true");
        try (XMLSlideShow source = new XMLSlideShow(new FileInputStream(arguments[0]));
             FileOutputStream out = new FileOutputStream(arguments[1])) {
            new SavePpt(source, new File(arguments[2])).made.write(out);
        }
    }
}
