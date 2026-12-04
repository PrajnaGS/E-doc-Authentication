import base64
import cv2
import numpy as np


# ============================================================
# BASE64 -> IMAGE
# ============================================================

def base64_to_image(signature_data):

    try:

        if not signature_data:
            return None

        # Remove data:image/png;base64,... prefix
        if "," in signature_data:
            signature_data = signature_data.split(",", 1)[1]

        image_bytes = base64.b64decode(signature_data)

        image_array = np.frombuffer(
            image_bytes,
            np.uint8
        )

        image = cv2.imdecode(
            image_array,
            cv2.IMREAD_GRAYSCALE
        )

        if image is None:
            print("IMAGE DECODE FAILED")
            return None

        print(
            "SIGNATURE IMAGE DECODED:",
            image.shape,
            "MIN:",
            int(np.min(image)),
            "MAX:",
            int(np.max(image))
        )

        return image

    except Exception as e:

        print(
            "SIGNATURE DECODE ERROR:",
            repr(e)
        )

        return None


# ============================================================
# PREPARE SIGNATURE
# ============================================================

def prepare_signature(img):

    if img is None:
        return None

    # White signature on dark background
    _, binary = cv2.threshold(
        img,
        200,
        255,
        cv2.THRESH_BINARY
    )

    points = cv2.findNonZero(binary)

    if points is None:
        print("NO SIGNATURE PIXELS FOUND")
        return None

    x, y, w, h = cv2.boundingRect(points)

    print(
        "SIGNATURE BOUNDING BOX:",
        x, y, w, h
    )

    # Ignore extremely tiny detections
    if w < 10 or h < 10:

        print("SIGNATURE DETECTION TOO SMALL")
        return None

    margin = 10

    x1 = max(
        0,
        x - margin
    )

    y1 = max(
        0,
        y - margin
    )

    x2 = min(
        binary.shape[1],
        x + w + margin
    )

    y2 = min(
        binary.shape[0],
        y + h + margin
    )

    cropped = binary[
        y1:y2,
        x1:x2
    ]

    return cropped
# ============================================================
# SHAPE SCORE
# ============================================================

def get_shape_score(sig1, sig2):

    contours1, _ = cv2.findContours(
        sig1,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )

    contours2, _ = cv2.findContours(
        sig2,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )

    if not contours1 or not contours2:

        print(
            "COULD NOT FIND SIGNATURE CONTOURS"
        )

        return 0

    # Combine all signature contours instead of
    # using only the largest one.

    contour1 = max(
        contours1,
        key=cv2.contourArea
    )

    contour2 = max(
        contours2,
        key=cv2.contourArea
    )

    difference = cv2.matchShapes(
        contour1,
        contour2,
        cv2.CONTOURS_MATCH_I1,
        0.0
    )

    print(
        "SHAPE DIFFERENCE:",
        difference
    )

    # Convert difference to score

    if difference <= 0.02:
        return 100

    if difference <= 0.05:
        return 95

    if difference <= 0.10:
        return 90

    if difference <= 0.20:
        return 80

    if difference <= 0.35:
        return 70

    if difference <= 0.50:
        return 60

    if difference <= 0.75:
        return 50

    if difference <= 1.0:
        return 40

    return 25


# ============================================================
# PIXEL SCORE
# ============================================================

def get_pixel_score(sig1, sig2):

    # Normalize

    a = sig1.astype(
        np.float32
    ) / 255.0

    b = sig2.astype(
        np.float32
    ) / 255.0

    # Calculate absolute difference

    difference = np.abs(
        a - b
    )

    mean_difference = np.mean(
        difference
    )

    score = (
        1.0 - mean_difference
    ) * 100

    print(
        "PIXEL SCORE:",
        score
    )

    return max(
        0,
        min(
            100,
            score
        )
    )


# ============================================================
# OVERLAP SCORE
# ============================================================

def get_overlap_score(sig1, sig2):

    _, binary1 = cv2.threshold(
        sig1,
        100,
        255,
        cv2.THRESH_BINARY
    )

    _, binary2 = cv2.threshold(
        sig2,
        100,
        255,
        cv2.THRESH_BINARY
    )

    # Dilate slightly so small drawing differences
    # don't destroy the overlap.

    kernel = np.ones(
        (5, 5),
        np.uint8
    )

    binary1 = cv2.dilate(
        binary1,
        kernel,
        iterations=1
    )

    binary2 = cv2.dilate(
        binary2,
        kernel,
        iterations=1
    )

    intersection = cv2.bitwise_and(
        binary1,
        binary2
    )

    union = cv2.bitwise_or(
        binary1,
        binary2
    )

    intersection_count = np.count_nonzero(
        intersection
    )

    union_count = np.count_nonzero(
        union
    )

    if union_count == 0:
        return 0

    score = (
        intersection_count /
        union_count
    ) * 100

    print(
        "OVERLAP SCORE:",
        score
    )

    return score


# ============================================================
# MAIN COMPARISON
# ============================================================

def compare_signatures(stored_signature, new_signature):

    print("=" * 70)
    print("SIGNATURE COMPARISON")
    print("=" * 70)

    # ------------------------------------------------
    # DECODE
    # ------------------------------------------------

    img1 = base64_to_image(stored_signature)
    img2 = base64_to_image(new_signature)

    if img1 is None or img2 is None:

        print("ERROR: Could not decode signatures.")
        return 0

    print(
        "STORED IMAGE:",
        img1.shape,
        "MIN:",
        img1.min(),
        "MAX:",
        img1.max()
    )

    print(
        "NEW IMAGE:",
        img2.shape,
        "MIN:",
        img2.min(),
        "MAX:",
        img2.max()
    )

    # ------------------------------------------------
    # PREPARE
    # ------------------------------------------------

    sig1 = prepare_signature(img1)
    sig2 = prepare_signature(img2)

    if sig1 is None or sig2 is None:

        print("ERROR: Could not detect signature.")
        return 0

    print(
        "PREPARED SIGNATURE 1:",
        sig1.shape
    )

    print(
        "PREPARED SIGNATURE 2:",
        sig2.shape
    )

    # ------------------------------------------------
    # CREATE BINARY MASKS
    # ------------------------------------------------

    _, mask1 = cv2.threshold(
        sig1,
        200,
        255,
        cv2.THRESH_BINARY
    )

    _, mask2 = cv2.threshold(
        sig2,
        200,
        255,
        cv2.THRESH_BINARY
    )

    # ------------------------------------------------
    # FIND SIGNATURE PIXELS
    # ------------------------------------------------

    points1 = cv2.findNonZero(mask1)
    points2 = cv2.findNonZero(mask2)

    if points1 is None or points2 is None:

        print("ERROR: Signature pixels not found.")
        return 0

    # ------------------------------------------------
    # CROP AGAIN TO SIGNATURE
    # ------------------------------------------------

    x1, y1, w1, h1 = cv2.boundingRect(points1)
    x2, y2, w2, h2 = cv2.boundingRect(points2)

    print(
        "SIGNATURE 1 BOX:",
        x1, y1, w1, h1
    )

    print(
        "SIGNATURE 2 BOX:",
        x2, y2, w2, h2
    )

    crop1 = mask1[
        y1:y1 + h1,
        x1:x1 + w1
    ]

    crop2 = mask2[
        y2:y2 + h2,
        x2:x2 + w2
    ]

    # ------------------------------------------------
    # NORMALIZE SIZE
    # ------------------------------------------------

    TARGET_WIDTH = 400
    TARGET_HEIGHT = 200

    def normalize_signature(crop):

        h, w = crop.shape

        if w == 0 or h == 0:
            return None

        scale = min(
            TARGET_WIDTH / w,
            TARGET_HEIGHT / h
        )

        new_w = max(
            1,
            int(w * scale)
        )

        new_h = max(
            1,
            int(h * scale)
        )

        resized = cv2.resize(
            crop,
            (new_w, new_h),
            interpolation=cv2.INTER_AREA
        )

        canvas = np.zeros(
            (TARGET_HEIGHT, TARGET_WIDTH),
            dtype=np.uint8
        )

        offset_x = (
            TARGET_WIDTH - new_w
        ) // 2

        offset_y = (
            TARGET_HEIGHT - new_h
        ) // 2

        canvas[
            offset_y:offset_y + new_h,
            offset_x:offset_x + new_w
        ] = resized

        return canvas

    normalized1 = normalize_signature(crop1)
    normalized2 = normalize_signature(crop2)

    if normalized1 is None or normalized2 is None:

        print("ERROR: Normalization failed.")
        return 0

        # ------------------------------------------------
    # STROKE-BASED SIGNATURE COMPARISON
    # ------------------------------------------------

    binary1 = (
        normalized1 > 127
    ).astype(np.uint8)

    binary2 = (
        normalized2 > 127
    ).astype(np.uint8)


    pixels1 = int(
        binary1.sum()
    )

    pixels2 = int(
        binary2.sum()
    )


    if pixels1 == 0 or pixels2 == 0:

        print(
            "ERROR: No signature strokes detected."
        )

        return 0


    # ------------------------------------------------
    # 1. EXACT STROKE OVERLAP - DICE SCORE
    # ------------------------------------------------

    intersection = np.logical_and(
        binary1,
        binary2
    ).sum()


    dice_score = (
        2.0 * intersection /
        (pixels1 + pixels2)
    ) * 100


    print(
        "EXACT STROKE SCORE:",
        dice_score
    )


    # ------------------------------------------------
    # 2. TOLERANT STROKE OVERLAP
    #
    # Allows a small natural difference in handwriting.
    # ------------------------------------------------

    kernel = np.ones(
        (9, 9),
        dtype=np.uint8
    )


    dilated1 = cv2.dilate(
        binary1,
        kernel,
        iterations=1
    )

    dilated2 = cv2.dilate(
        binary2,
        kernel,
        iterations=1
    )


    matched1 = np.logical_and(
        binary1,
        dilated2
    ).sum()


    matched2 = np.logical_and(
        binary2,
        dilated1
    ).sum()


    coverage1 = (
        matched1 /
        pixels1
    ) * 100


    coverage2 = (
        matched2 /
        pixels2
    ) * 100


    tolerant_score = (
        coverage1 +
        coverage2
    ) / 2


    print(
        "TOLERANT STROKE SCORE:",
        tolerant_score
    )


    # ------------------------------------------------
    # 3. SIGNATURE SHAPE / ASPECT RATIO
    # ------------------------------------------------

    ratio1 = (
        w1 /
        max(h1, 1)
    )

    ratio2 = (
        w2 /
        max(h2, 1)
    )


    ratio_score = (
        min(
            ratio1,
            ratio2
        )
        /
        max(
            ratio1,
            ratio2
        )
    ) * 100


    print(
        "SHAPE SCORE:",
        ratio_score
    )


    # ------------------------------------------------
    # 4. SIGNATURE INK AMOUNT
    # ------------------------------------------------

    ink_score = (
        min(
            pixels1,
            pixels2
        )
        /
        max(
            pixels1,
            pixels2
        )
    ) * 100


    print(
        "INK SCORE:",
        ink_score
    )


    # ------------------------------------------------
    # FINAL SIGNATURE SCORE
    # ------------------------------------------------

    final_score = (
        tolerant_score * 0.55
        +
        dice_score * 0.20
        +
        ratio_score * 0.15
        +
        ink_score * 0.10
    )


    final_score = max(
        0,
        min(
            100,
            float(final_score)
        )
    )


    print(
        "FINAL SIGNATURE SCORE:",
        round(
            final_score,
            2
        )
    )

    print("=" * 70)


    return final_score