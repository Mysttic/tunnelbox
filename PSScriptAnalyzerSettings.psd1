# Ustawienia PSScriptAnalyzer dla każdego skryptu .ps1 w repozytorium (Mysttic/tunnelbox#21).
# Uruchamia je .github/scripts/analiza-ps1.ps1, w CI job powershell w Windows PowerShell 5.1.
#
# Zestaw reguł jest stały (IncludeRules): nowa wersja analizatora nie dokłada reguł sama, więc
# PR nie pada od aktualizacji obrazu runnera. Nową regułę dopisuje się tu świadomie, razem
# z poprawkami skryptów.
#
# Poza zestawem zostają reguły, których skrypty celowo nie spełniają:
# - PSAvoidUsingWriteHost: start.ps1 i helpery to narzędzia konsolowe, a kolorowy komunikat
#   dla użytkownika jest ich wynikiem;
# - PSAvoidUsingPositionalParameters, PSUseSingularNouns: styl wywołań i nazw funkcji;
# - PSUseShouldProcessForStateChangingFunctions: funkcje pomocnicze wewnątrz skryptów, nie
#   polecenia z -WhatIf;
# - PSAvoidUsingEmptyCatchBlock: pusty catch tam, gdzie błąd jest spodziewany i bez znaczenia
#   (np. próba włączenia TLS 1.2, odpytywanie panelu w pętli);
# - PSReviewUnusedParameter: nie widzi użycia parametrów skryptu w jego funkcjach (post-bmc.ps1);
# - formatowanie (wcięcia, klamry, długość linii, wielkość liter, cudzysłowy), reguły DSC
#   i manifestów modułów (w repozytorium ich nie ma) oraz reguły zgodności poleceń i typów,
#   które wymagają profili platform: polecenia sprawdza uruchomienie skryptów w 5.1.
@{
    IncludeRules = @(
        'PSAvoidAssignmentToAutomaticVariable'
        'PSAvoidDefaultValueForMandatoryParameter'
        'PSAvoidDefaultValueSwitchParameter'
        'PSAvoidGlobalAliases'
        'PSAvoidGlobalFunctions'
        'PSAvoidGlobalVars'
        'PSAvoidInvokingEmptyMembers'
        'PSAvoidMultipleTypeAttributes'
        'PSAvoidNullOrEmptyHelpMessageAttribute'
        'PSAvoidOverwritingBuiltInCmdlets'
        'PSAvoidShouldContinueWithoutForce'
        'PSAvoidTrailingWhitespace'
        'PSAvoidUsingAllowUnencryptedAuthentication'
        'PSAvoidUsingBrokenHashAlgorithms'
        'PSAvoidUsingCmdletAliases'
        'PSAvoidUsingComputerNameHardcoded'
        'PSAvoidUsingConvertToSecureStringWithPlainText'
        'PSAvoidUsingInvokeExpression'
        'PSAvoidUsingPlainTextForPassword'
        'PSAvoidUsingUsernameAndPasswordParams'
        'PSAvoidUsingWMICmdlet'
        'PSMisleadingBacktick'
        'PSPossibleIncorrectComparisonWithNull'
        'PSPossibleIncorrectUsageOfAssignmentOperator'
        'PSPossibleIncorrectUsageOfRedirectionOperator'
        'PSReservedCmdletChar'
        'PSReservedParams'
        'PSShouldProcess'
        'PSUseApprovedVerbs'
        'PSUseBOMForUnicodeEncodedFile'
        'PSUseCmdletCorrectly'
        'PSUseCompatibleSyntax'
        'PSUseDeclaredVarsMoreThanAssignments'
        'PSUseLiteralInitializerForHashtable'
        'PSUseOutputTypeCorrectly'
        'PSUseProcessBlockForPipelineCommand'
        'PSUsePSCredentialType'
        'PSUseSupportsShouldProcess'
        'PSUseUsingScopeModifierInNewRunspaces'
    )
    Rules = @{
        # Składnia, którą rozumieją Windows PowerShell 5.1 u użytkowników i pwsh 7 w workflow
        # (post-bmc.ps1). Składnię dostępną dopiero w pwsh 7 (&&, ??) odrzuca już parser 5.1
        # w analiza-ps1.ps1, a reguła łapie też to, czego pwsh 7 nie ma (np. workflow).
        PSUseCompatibleSyntax = @{
            Enable = $true
            TargetVersions = @('5.1', '7.0')
        }
    }
}
