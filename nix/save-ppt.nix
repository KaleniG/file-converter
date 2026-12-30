# PowerPoint's old format, which ONLYOFFICE only reads: written with Apache POI.
{
  lib,
  stdenvNoCC,
  fetchurl,
  jdk,
  jre_minimal,
  makeWrapper,
}:

let
  jar = path: hash: fetchurl {
    url = "https://repo1.maven.org/maven2/${path}.jar";
    inherit hash;
  };
  jars = [
    (jar "org/apache/poi/poi/5.5.1/poi-5.5.1" "sha256-bFLodsp1d1oRtW5LNqdUH2goJ/VkBnJfzYdWC3ku49g=")
    (jar "org/apache/poi/poi-scratchpad/5.5.1/poi-scratchpad-5.5.1" "sha256-JMP0B+/1F0MtXP1WKLa4oJH5TB27dIE4RZm1oPvu3rk=")
    (jar "org/apache/poi/poi-ooxml/5.5.1/poi-ooxml-5.5.1" "sha256-vXvi/f4/0sFoT6gTNRwnmP1ja0T2I24GdFANT4/xwvk=")
    (jar "org/apache/poi/poi-ooxml-lite/5.5.1/poi-ooxml-lite-5.5.1" "sha256-5uN63rbW7otA7Eka2VXZNNj5mCerBQ8QWxgoblmx2ec=")
    (jar "org/apache/xmlbeans/xmlbeans/5.3.0/xmlbeans-5.3.0" "sha256-bMado7TTW4PF5HfNTauiBORBCYM+NK8rmoosh4gomRc=")
    (jar "org/apache/logging/log4j/log4j-api/2.24.3/log4j-api-2.24.3" "sha256-W0oKDNDnUd7UMcFiRCvb3VMyjR+Lsrrl/Bu+7g9m2A8=")
    (jar "org/apache/commons/commons-compress/1.28.0/commons-compress-1.28.0" "sha256-4VIpRSGEVvNkmjm8Sv1wzkvUZiIVGdun03jyFBpGQso=")
    (jar "org/apache/commons/commons-lang3/3.18.0/commons-lang3-3.18.0" "sha256-Tu6ujSDAeKu2SwFewVit04OsWBVxzdxFxo8MmuAjByA=")
    (jar "commons-io/commons-io/2.21.0/commons-io-2.21.0" "sha256-fWQ6Kv6osFi3YqpvuQ5bJW9scpc5+LN4TDNw3cYJ6I0=")
    (jar "org/apache/commons/commons-collections4/4.5.0/commons-collections4-4.5.0" "sha256-APkyY8JnviAbiuUhtEpxNycbFmiENTQL9inbG6wKWEU=")
    (jar "org/apache/commons/commons-math3/3.6.1/commons-math3-3.6.1" "sha256-HlbXsFjSi2Wr0la4RY44hbZ0wdWI+kPNfRy7nH7yswg=")
    (jar "commons-codec/commons-codec/1.20.0/commons-codec-1.20.0" "sha256-avZllfn2p7tYzmZRjWiI1AtUfDZtImLwZnbu4ZUo/2Y=")
    (jar "com/zaxxer/SparseBitSet/1.3/SparseBitSet-1.3" "sha256-92uFrbDAByGuJnt8/eTaf3HTEhzCFgyfwAwMifjFPIo=")
  ];
  jre = jre_minimal.override {
    inherit jdk;
    modules = [
      "java.base"
      "java.desktop"
    ];
  };
in
stdenvNoCC.mkDerivation {
  pname = "save-ppt";
  version = "1.0";
  src = ../ppt;

  nativeBuildInputs = [
    jdk
    makeWrapper
  ];

  buildPhase = ''
    javac -Xlint:all,-classfile,-processing,-path -Werror -cp ${lib.concatStringsSep ":" jars} -d classes SavePpt.java
  '';

  installPhase = ''
    mkdir -p $out/share/java
    cp -r classes $out/share/java/save-ppt
    makeWrapper ${jre}/bin/java $out/bin/save-ppt \
      --add-flags "-Xshare:auto -XX:+UseSerialGC -XX:TieredStopAtLevel=1 -cp $out/share/java/save-ppt:${lib.concatStringsSep ":" jars} SavePpt"
  '';

  meta = {
    description = "Saves presentations in PowerPoint's format from before 2007";
    license = lib.licenses.mit;
    mainProgram = "save-ppt";
  };
}
